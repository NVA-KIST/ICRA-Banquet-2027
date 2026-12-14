"""Replace explicitly mapped embedded media and export referenced video files."""
import hashlib
import json
import posixpath
from pathlib import Path
from zipfile import ZipFile
from lxml import etree as ET

NS = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}


def sync_media(root, config):
    deck = root / config['deck']
    destination = root / config['video_directory']
    with ZipFile(deck) as archive:
        entries = archive.infolist()
        contents = {entry.filename: archive.read(entry.filename) for entry in entries}
    for embedded, source in config['replacements'].items():
        if embedded not in contents:
            raise ValueError(f'Missing embedded media: {embedded}')
        contents[embedded] = (root / source).read_bytes()
    relations = {r.get('Id'): r.get('Target') for r in
                 ET.fromstring(contents['ppt/_rels/presentation.xml.rels'])}
    videos = {}
    slides = ET.fromstring(contents['ppt/presentation.xml']).find('p:sldIdLst', NS)
    for page, slide in enumerate(slides, 1):
        target = relations[slide.get('{'+NS['r']+'}id')]
        part = target.lstrip('/') if target.startswith('/') else posixpath.normpath('ppt/'+target)
        relpart = part.replace('/slides/', '/slides/_rels/') + '.rels'
        for rel in ET.fromstring(contents[relpart]):
            if not rel.get('Type').endswith(('/video', '/media')):
                continue
            if rel.get('TargetMode') == 'External':
                raise ValueError('External media requires explicit handling')
            target = rel.get('Target')
            name = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.dirname(part)+'/'+target)
            videos.setdefault(name, set()).add(page)
    temporary = deck.with_suffix('.tmp.pptx')
    with ZipFile(temporary, 'w') as archive:
        for entry in entries:
            archive.writestr(entry, contents[entry.filename])
    with ZipFile(temporary) as archive:
        assert archive.testzip() is None
    temporary.replace(deck)
    destination.mkdir(parents=True, exist_ok=True)
    records = []
    for name, pages in videos.items():
        blob = contents[name]
        target = destination / Path(name).name
        temporary = target.with_suffix('.tmp.mp4')
        temporary.write_bytes(blob)
        temporary.replace(target)
        digest = hashlib.sha256(blob).hexdigest()
        assert hashlib.sha256(target.read_bytes()).hexdigest() == digest
        records.append({'file': target.name, 'pages': sorted(pages), 'bytes': len(blob), 'sha256': digest})
    (destination/'video_index.json').write_text(json.dumps({'source': str(deck), 'videos': records}, ensure_ascii=False, indent=2)+'\n')
    return {'replaced_media': len(config['replacements']), 'exported_videos': len(records)}


def make_gif(source, destination, speed=1.5, width=720):
    """Keep every source frame, accelerate timestamps, and quantize GIF delays."""
    import subprocess
    try:
        import imageio_ffmpeg
    except ModuleNotFoundError:
        import sys
        sys.path.extend(str(p) for p in (Path(__file__).resolve().parents[2]/'.venv/lib').glob('python*/site-packages'))
        import imageio_ffmpeg
    from PIL import Image, ImageSequence
    reader = imageio_ffmpeg.read_frames(str(source))
    metadata = next(reader)
    reader.close()
    fps = metadata['fps'] * speed
    filters = (f'[0:v]setpts=(PTS-STARTPTS)/{speed},fps={fps},'
               f'scale=min({width}\\,iw):-2:flags=lanczos,split[a][b];'
               '[a]palettegen=stats_mode=diff[p];'
               '[b][p]paletteuse=dither=bayer:bayer_scale=3')
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix('.tmp.gif')
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-loglevel', 'error',
                    '-threads', '4', '-filter_complex_threads', '2', '-i', str(source),
                    '-filter_complex', filters, '-loop', '0', str(temporary)], check=True)
    with Image.open(temporary) as gif:
        duration = sum(frame.info.get('duration', 0) for frame in ImageSequence.Iterator(gif))/1000
        frames, size, loop = gif.n_frames, gif.size, gif.info.get('loop')
    assert loop == 0 and frames >= 1
    expected = metadata['duration']/speed
    assert abs(duration-expected) <= max(.2, 1/metadata['fps']), (source, duration, expected)
    temporary.replace(destination)
    return {'file': str(destination), 'source': str(source), 'speed': speed,
            'frames': frames, 'duration_s': duration, 'source_duration_s': metadata['duration'],
            'size': size, 'loop': loop, 'sha256': hashlib.sha256(destination.read_bytes()).hexdigest()}


def sync_gifs(root, config):
    """Prepare all conversions before publishing any MP4, GIF, or PPT changes."""
    from tempfile import TemporaryDirectory
    # Keep scratch data on the presentation filesystem and clean it on failure.
    with TemporaryDirectory(prefix='.gif-sync-', dir=(root/config['deck']).parent) as scratch:
        return _sync_gifs(root, config, Path(scratch))


def _sync_gifs(root, config, staging):
    """Replace native video pictures after the complete conversion batch succeeds."""
    from zipfile import ZIP_DEFLATED
    ns = dict(NS, a='http://schemas.openxmlformats.org/drawingml/2006/main')
    rkey = '{'+ns['r']+'}'
    deck = root/config['deck']
    folder = root/config['gif_directory']
    manifest = folder/'gif_index.json'
    with ZipFile(deck) as z:
        data = {n: z.read(n) for n in z.namelist()}
    relations = {r.get('Id'): r.get('Target') for r in ET.fromstring(data['ppt/_rels/presentation.xml.rels'])}
    slides = ET.fromstring(data['ppt/presentation.xml']).find('p:sldIdLst', ns)
    def resolve(part, target):
        return target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.dirname(part)+'/'+target)
    records = []
    for page, slide in enumerate(slides, 1):
        part = resolve('ppt/presentation.xml', relations[slide.get(rkey+'id')])
        relpart = part.replace('/slides/', '/slides/_rels/')+'.rels'
        xml, relxml = ET.fromstring(data[part]), ET.fromstring(data[relpart])
        relmap = {r.get('Id'): r for r in relxml}
        for pic in xml.findall('.//p:pic', ns):
            video = pic.find('.//a:videoFile', ns)
            if video is None:
                continue
            video_part = resolve(part, relmap[video.get(rkey+'link')].get('Target'))
            records.append({'page': page, 'slide': part, 'shape_id': pic.find('p:nvPicPr/p:cNvPr', ns).get('id'),
                            'video_part': video_part, 'gif_part': 'ppt/media/'+Path(video_part).stem+'.gif'})
    if not records:
        records = json.loads(manifest.read_text())['pictures']
    for replacement in config['replacements'].values():
        source = root/replacement
        if not source.is_file():
            raise FileNotFoundError(f'Explicit replacement file is missing: {source}')
    # Preserve MP4 masters outside the PPT; do not retain duplicate video objects.
    converted = {}
    pending = []
    for rec in records:
        video_part = rec['video_part']
        if video_part in converted:
            continue
        master = root/config['video_directory']/Path(video_part).name
        source = root/config['replacements'][video_part] if video_part in config['replacements'] else master
        item = staging/str(len(converted))
        item.mkdir()
        staged_master = item/master.name
        staged_master.write_bytes(source.read_bytes() if source.exists() else data[video_part])
        gif = folder/Path(rec['gif_part']).name
        staged_gif = item/gif.name
        stats = make_gif(staged_master, staged_gif, config.get('gif_speed', 1.5), config.get('gif_width', 720))
        # Notes and manifests must reference persistent paths, not scratch files.
        stats.update(file=str(gif), source=str(source if source.exists() else master))
        converted[video_part] = stats
        data[rec['gif_part']] = staged_gif.read_bytes()
        pending.extend([(staged_master, master), (staged_gif, gif)])
        print('GIF_READY', gif.name, stats['frames'], stats['duration_s'], flush=True)
    for page, slide in enumerate(slides, 1):
        part = resolve('ppt/presentation.xml', relations[slide.get(rkey+'id')])
        selected = [r for r in records if r['slide'] == part]
        if not selected:
            continue
        relpart = part.replace('/slides/', '/slides/_rels/')+'.rels'
        xml, relxml = ET.fromstring(data[part]), ET.fromstring(data[relpart])
        ids = {r['shape_id'] for r in selected}
        for rec in selected:
            pic = next(p for p in xml.findall('.//p:pic', ns) if p.find('p:nvPicPr/p:cNvPr',ns).get('id')==rec['shape_id'])
            rid = 'rIdAnimatedGif'+rec['shape_id']
            rel = next((r for r in relxml if r.get('Id')==rid), None)
            if rel is None:
                rel = ET.SubElement(relxml, '{http://schemas.openxmlformats.org/package/2006/relationships}Relationship', Id=rid)
            rel.set('Type', ns['r']+'/image');rel.set('Target', '/'+rec['gif_part'])
            pic.find('p:blipFill/a:blip',ns).set(rkey+'embed', rid)
            for node in list(pic.findall('.//a:videoFile',ns)) + list(pic.findall('.//a:hlinkClick',ns)):
                node.getparent().remove(node)
            nv = pic.find('p:nvPicPr/p:nvPr',ns)
            for ext in list(nv):
                if ET.QName(ext).localname=='extLst':nv.remove(ext)
        for node in list(xml.findall('.//p:video',ns)):
            target=node.find('.//p:spTgt',ns)
            if target is not None and target.get('spid') in ids:node.getparent().remove(node)
        timing=xml.find('p:timing',ns)
        if timing is not None and not timing.findall('.//p:spTgt',ns):xml.remove(timing)
        for rel in list(relxml):
            if rel.get('Type').endswith(('/video','/media')):relxml.remove(rel)
        note = next((r for r in relxml if r.get('Type').endswith('/notesSlide')),None)
        if note is not None:
            npart=resolve(part,note.get('Target'));nr=ET.fromstring(data[npart])
            body=next(s for s in nr.findall('.//p:sp',ns) if s.find('.//p:ph',ns) is not None and s.find('.//p:ph',ns).get('type')=='body').find('p:txBody',ns)
            for old in list(body):
                if ''.join(old.itertext()).startswith('GIF 1.5x:'):body.remove(old)
            for rec in selected:
                stats=converted[rec['video_part']]
                for text in ['GIF 1.5x: '+stats['file'], 'GIF 1.5x: 원본 MP4 '+stats['source']]:
                    par=ET.SubElement(body,'{'+ns['a']+'}p');run=ET.SubElement(par,'{'+ns['a']+'}r');ET.SubElement(run,'{'+ns['a']+'}t').text=text
            data[npart]=ET.tostring(nr,xml_declaration=True,encoding='UTF-8',standalone=True)
        data[part]=ET.tostring(xml,xml_declaration=True,encoding='UTF-8',standalone=True)
        data[relpart]=ET.tostring(relxml,xml_declaration=True,encoding='UTF-8',standalone=True)
    for embedded, source in config['replacements'].items():
        if not embedded.endswith('.mp4') and embedded in data and (root/source).exists():data[embedded]=(root/source).read_bytes()
    for rec in records:data.pop(rec['video_part'],None)
    types=ET.fromstring(data['[Content_Types].xml']);ct='{http://schemas.openxmlformats.org/package/2006/content-types}'
    if not any(e.get('Extension')=='gif' for e in types):ET.SubElement(types,ct+'Default',Extension='gif',ContentType='image/gif')
    for e in list(types):
        if e.get('PartName','').lstrip('/') in {r['video_part'] for r in records}:types.remove(e)
    data['[Content_Types].xml']=ET.tostring(types,xml_declaration=True,encoding='UTF-8',standalone=True)
    temporary=staging/'updated.pptx'
    with ZipFile(temporary,'w',compression=ZIP_DEFLATED) as z:
        for name,blob in data.items():z.writestr(name,blob)
    with ZipFile(temporary) as z:assert z.testzip() is None
    # All GIF conversions and PPT construction succeeded.  Publish each file
    # through a temporary sibling, including destinations on another drive.
    # This is a conversion-failure barrier, not a crash-atomic multi-file commit.
    import shutil
    from tempfile import NamedTemporaryFile
    for prepared, target in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(prefix='.'+target.name+'.', suffix='.tmp', dir=target.parent, delete=False) as f:
            sibling = Path(f.name)
        try:
            shutil.copyfile(prepared, sibling)
            sibling.replace(target)
        finally:
            sibling.unlink(missing_ok=True)
    temporary.replace(deck)
    video_records = [{'file': Path(name).name, 'pages': sorted({r['page'] for r in records if r['video_part']==name}), 'bytes': (root/config['video_directory']/Path(name).name).stat().st_size, 'sha256': hashlib.sha256((root/config['video_directory']/Path(name).name).read_bytes()).hexdigest()} for name in converted]
    (root/config['video_directory']/'video_index.json').write_text(json.dumps({'source':str(deck),'videos':video_records},ensure_ascii=False,indent=2)+'\n')
    manifest.write_text(json.dumps({'deck':str(deck),'pictures':records,'gifs':list(converted.values())},ensure_ascii=False,indent=2)+'\n')
    return {'gif_pictures':len(records),'unique_gifs':len(converted)}

"""Exercise batch conversion failures with real FFmpeg and temporary PPT fixtures."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'src'))
from presentation.media import sync_gifs


class GifBatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.extend(str(p) for p in (ROOT/'.venv/lib').glob('python*/site-packages'))
        import imageio_ffmpeg
        with tempfile.TemporaryDirectory() as td:
            video = Path(td)/'valid.mp4'
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-loglevel', 'error',
                            '-f', 'lavfi', '-i', 'color=c=blue:s=32x32:r=6:d=1',
                            '-c:v', 'mpeg4', str(video)], check=True)
            cls.video = video.read_bytes()

    def fixture(self, root, bad=None, embedded=False):
        (root/'videos').mkdir(); (root/'gifs').mkdir()
        p='http://schemas.openxmlformats.org/presentationml/2006/main'
        a='http://schemas.openxmlformats.org/drawingml/2006/main'
        r='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
        rel='http://schemas.openxmlformats.org/package/2006/relationships'
        pics=[];rels=[];replacements={}
        for i in range(2):
            source=root/f'source{i}.mp4'
            if not embedded:
                source.write_bytes(b'invalid MP4' if bad==i else self.video)
                replacements[f'ppt/media/video{i}.mp4']=source.name
            (root/f'videos/video{i}.mp4').write_bytes(b'old master')
            (root/f'gifs/video{i}.gif').write_bytes(b'old gif')
            pics.append(f'<p:pic><p:nvPicPr><p:cNvPr id="{i+1}"/><p:nvPr><a:videoFile r:link="v{i}"/></p:nvPr></p:nvPicPr><p:blipFill><a:blip r:embed="poster"/></p:blipFill></p:pic>')
            rels.append(f'<Relationship Id="v{i}" Type="{r}/video" Target="../media/video{i}.mp4"/>')
        with ZipFile(root/'deck.pptx','w') as z:
            z.writestr('ppt/presentation.xml',f'<p:presentation xmlns:p="{p}" xmlns:r="{r}"><p:sldIdLst><p:sldId id="256" r:id="s1"/></p:sldIdLst></p:presentation>')
            z.writestr('ppt/_rels/presentation.xml.rels',f'<Relationships xmlns="{rel}"><Relationship Id="s1" Target="slides/slide1.xml"/></Relationships>')
            z.writestr('ppt/slides/slide1.xml',f'<p:sld xmlns:p="{p}" xmlns:a="{a}" xmlns:r="{r}"><p:cSld><p:spTree>'+''.join(pics)+'</p:spTree></p:cSld></p:sld>')
            z.writestr('ppt/slides/_rels/slide1.xml.rels',f'<Relationships xmlns="{rel}">'+''.join(rels)+'</Relationships>')
            z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            for i in range(2):z.writestr(f'ppt/media/video{i}.mp4',self.video)
        for name in ['videos/video_index.json','gifs/gif_index.json']:(root/name).write_text('{}')
        if embedded:
            # Force extraction of embedded MP4s, without creating source files.
            for i in range(2):(root/f'videos/video{i}.mp4').unlink()
        return {'deck':'deck.pptx','video_directory':'videos','gif_directory':'gifs','replacements':replacements,'gif_width':32,'gif_speed':1.5}

    def snapshot(self, root):
        return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}

    def check_failure(self, bad):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);config=self.fixture(root,bad=bad);before=self.snapshot(root)
            with self.assertRaises(OSError):sync_gifs(root,config)
            self.assertEqual(before,self.snapshot(root))
            self.assertFalse(list(root.glob('.gif-sync-*')))

    def test_missing_explicit_replacement_preserves_all_files(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);config=self.fixture(root)
            (root/'source1.mp4').unlink()
            before=self.snapshot(root)
            with self.assertRaisesRegex(FileNotFoundError, 'Explicit replacement'):
                sync_gifs(root,config)
            self.assertEqual(before,self.snapshot(root))
            self.assertFalse(list(root.glob('.gif-sync-*')))

    def test_first_conversion_failure_preserves_all_files(self):self.check_failure(0)
    def test_later_conversion_failure_preserves_earlier_media(self):self.check_failure(1)

    def check_success(self, embedded=False):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);config=self.fixture(root,embedded=embedded)
            for iteration in range(2):
                self.assertEqual(sync_gifs(root,config),{'gif_pictures':2,'unique_gifs':2})
                manifest=json.loads((root/'gifs/gif_index.json').read_text())
                with ZipFile(root/'deck.pptx') as z:
                    self.assertIsNone(z.testzip())
                    for i in range(2):
                        self.assertEqual((root/f'videos/video{i}.mp4').read_bytes(),self.video)
                        self.assertEqual(z.read(f'ppt/media/video{i}.gif'),(root/f'gifs/video{i}.gif').read_bytes())
                        self.assertNotIn(f'ppt/media/video{i}.mp4',z.namelist())
                for record in manifest['gifs']:
                    self.assertTrue(Path(record['file']).exists())
                    self.assertTrue(Path(record['source']).exists())
                    self.assertNotIn('.gif-sync-',json.dumps(record))
                self.assertFalse(list(root.glob('.gif-sync-*')))

    def test_success_and_manifest_based_repeat(self):self.check_success()
    def test_embedded_source_fallback_and_repeat(self):self.check_success(embedded=True)


if __name__=='__main__':unittest.main()

"""Apply project PowerPoint defaults while preserving unrelated package parts."""
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
ET.register_namespace('a', A)
ET.register_namespace('p', P)


def apply_defaults(pptx, config):
    pptx = Path(pptx)
    anchor = json.loads(Path(config).read_text())['table_vertical_anchor']
    if anchor not in {'t', 'ctr', 'b'}:
        raise ValueError('Unsupported table vertical anchor')
    changed = {}; tables = cells = 0
    with zipfile.ZipFile(pptx) as source:
        for name in source.namelist():
            if not (name.startswith('ppt/slides/slide') and name.endswith('.xml')):
                continue
            root = ET.fromstring(source.read(name)); found = root.findall('.//{' + A + '}tbl')
            tables += len(found)
            for table in found:
                for cell in table.findall('./{' + A + '}tr/{' + A + '}tc'):
                    props = cell.find('{' + A + '}tcPr')
                    if props is None:
                        props = ET.SubElement(cell, '{' + A + '}tcPr')
                    props.set('anchor', anchor)
                    body = cell.find('{' + A + '}txBody/{' + A + '}bodyPr')
                    if body is not None:
                        body.set('anchor', anchor)
                    cells += 1
            if found:
                changed[name] = ET.tostring(root, encoding='utf-8', xml_declaration=True)
        temporary = pptx.with_suffix('.formatting.pptx')
        with zipfile.ZipFile(temporary, 'w') as output:
            for item in source.infolist():
                output.writestr(item, changed.get(item.filename, source.read(item.filename)))
    with zipfile.ZipFile(temporary) as result:
        assert result.testzip() is None
    os.replace(temporary, pptx)
    return {'tables': tables, 'cells': cells, 'vertical_anchor': anchor}

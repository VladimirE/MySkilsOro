"""SVG inspection, sanitization and rendering.

- When the markup declares a DOCTYPE or ENTITY, it is refused before parsing (XXE, entity expansion).
- When an SVG holds an <image> and no other geometry, it is a raster wrapped in SVG, not a vector.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

SVG_NS = 'http://www.w3.org/2000/svg'
XLINK_NS = 'http://www.w3.org/1999/xlink'
ET.register_namespace('', SVG_NS)
ET.register_namespace('xlink', XLINK_NS)

GEOMETRY = {'path', 'rect', 'circle', 'ellipse', 'polygon', 'polyline', 'line'}
UNSAFE_ELEMENTS = {'script', 'foreignObject', 'iframe', 'embed', 'object', 'audio', 'video', 'handler', 'listener'}
EDITOR_NAMESPACES = ('sodipodi', 'inkscape', 'adobe.com', 'sketch', 'figma', 'serif.com', 'purl.org/dc', 'creativecommons', 'w3.org/1999/02/22-rdf')
HREF_ATTRS = ('href', f'{{{XLINK_NS}}}href')
_EXTERNAL_URL = re.compile(r'url\(\s*["\']?\s*(?!#|data:)', re.I)


class SvgError(Exception):
    pass


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def parse(data: bytes) -> ET.Element:
    if re.search(rb'<!DOCTYPE|<!ENTITY', data, re.I):
        raise SvgError('declares a DOCTYPE/ENTITY; refused to avoid entity expansion and external entities')
    try:
        root = ET.fromstring(data)
    except ET.ParseError as err:
        raise SvgError(f'not well-formed XML: {err}') from None
    if _local(root.tag) != 'svg':
        raise SvgError(f'root element is <{_local(root.tag)}>, not <svg>')
    if root.tag != f'{{{SVG_NS}}}svg':
        ns = root.tag[1:].split('}')[0] if root.tag.startswith('{') else 'none'
        raise SvgError(f'root <svg> is not in the SVG namespace (xmlns is {ns!r}, expected {SVG_NS!r}); browsers will not render it')
    return root


def _num(value: str | None) -> float | None:
    if not value:
        return None
    match = re.match(r'^\s*([0-9.]+)\s*(px)?\s*$', value)
    return float(match.group(1)) if match else None


def inspect(data: bytes) -> dict:
    """Facts about an SVG; never modifies it."""
    root = parse(data)
    counts: dict[str, int] = {}
    unsafe, external, raster_images, event_attrs = [], [], 0, 0
    for el in root.iter():
        name = _local(el.tag)
        counts[name] = counts.get(name, 0) + 1
        if name in UNSAFE_ELEMENTS:
            unsafe.append(f'<{name}>')
        for attr, value in el.attrib.items():
            aname = _local(attr)
            if aname.lower().startswith('on'):
                event_attrs += 1
            if attr in HREF_ATTRS:
                v = value.strip().lower()
                if v.startswith('javascript:'):
                    unsafe.append('javascript: URL')
                elif name == 'image' and v.startswith('data:image'):
                    raster_images += 1
                elif not v.startswith('#') and not v.startswith('data:'):
                    external.append(value[:120])
            if aname == 'style' and _EXTERNAL_URL.search(value):
                external.append('style url()')
        if name == 'style' and el.text and ('@import' in el.text or _EXTERNAL_URL.search(el.text)):
            external.append('<style> @import/url()')
    if event_attrs:
        unsafe.append(f'{event_attrs} on* event attribute(s)')
    geometry = sum(counts.get(t, 0) for t in GEOMETRY)
    text_nodes = counts.get('text', 0)
    view_box = root.get('viewBox')
    width, height = _num(root.get('width')), _num(root.get('height'))
    vb = [float(x) for x in re.split(r'[\s,]+', view_box.strip())] if view_box else None
    if vb and len(vb) == 4 and (width is None or height is None):
        width, height = width or vb[2], height or vb[3]
    genuine = geometry > 0 and raster_images == 0
    return {
        'viewBox': view_box,
        'width': width,
        'height': height,
        'hasViewBox': bool(vb and len(vb) == 4 and vb[2] > 0 and vb[3] > 0),
        'hasExplicitSize': root.get('width') is not None and root.get('height') is not None,
        'geometryElements': geometry,
        'textElements': text_nodes,
        'embeddedRasterImages': raster_images,
        'externalReferences': external,
        'unsafe': unsafe,
        'isGenuineVector': genuine,
        'isRasterWrapped': raster_images > 0 and geometry == 0,
        'dependsOnFonts': text_nodes > 0,
    }


def sanitize(data: bytes) -> bytes:
    """A copy with scripts, event handlers, external references and editor metadata removed, and size attributes set."""
    root = parse(data)

    def clean(parent: ET.Element) -> None:
        for child in list(parent):
            if not isinstance(child.tag, str):  # comments, processing instructions
                parent.remove(child)
                continue
            name = _local(child.tag)
            ns = child.tag[1:].split('}')[0] if child.tag.startswith('{') else SVG_NS
            if name in UNSAFE_ELEMENTS or name in ('metadata',) or any(e in ns for e in EDITOR_NAMESPACES):
                parent.remove(child)
                continue
            if name == 'style' and child.text:
                child.text = re.sub(r'@import[^;]+;', '', child.text)
            clean(child)
        for attr in list(parent.attrib):
            aname = _local(attr)
            ns = attr[1:].split('}')[0] if attr.startswith('{') else ''
            value = parent.attrib[attr].strip().lower()
            if aname.lower().startswith('on') or any(e in ns for e in EDITOR_NAMESPACES):
                del parent.attrib[attr]
            elif attr in HREF_ATTRS and not (value.startswith('#') or value.startswith('data:image/')):
                del parent.attrib[attr]
            elif aname == 'style' and _EXTERNAL_URL.search(parent.attrib[attr]):
                del parent.attrib[attr]

    clean(root)
    _ensure_size(root)
    return ET.tostring(root, encoding='utf-8', xml_declaration=False)


def _ensure_size(root: ET.Element) -> None:
    view_box = root.get('viewBox')
    width, height = _num(root.get('width')), _num(root.get('height'))
    if view_box:
        vb = [float(x) for x in re.split(r'[\s,]+', view_box.strip())]
        if len(vb) == 4 and (root.get('width') is None or root.get('height') is None):
            root.set('width', _fmt(vb[2]))
            root.set('height', _fmt(vb[3]))
    elif width and height:
        root.set('viewBox', f'0 0 {_fmt(width)} {_fmt(height)}')


def _fmt(value: float) -> str:
    return ('%.3f' % value).rstrip('0').rstrip('.')


def minify(data: bytes) -> bytes:
    """Whitespace between tags only; geometry is left untouched so nothing visible changes."""
    return re.sub(rb'>\s+<', b'><', data).strip()


def render(svg_path: Path, width: int, out_png: Path, height: int | None = None) -> Path:
    """Rasterize with rsvg-convert, which does not fetch network resources."""
    tool = shutil.which('rsvg-convert')
    if not tool:
        raise SvgError('rsvg-convert not found (macOS: brew install librsvg; Debian/Ubuntu: apt install librsvg2-bin)')
    cmd = [tool, '-w', str(width)]
    if height:
        cmd += ['-h', str(height), '--keep-aspect-ratio']
    cmd += ['-o', str(out_png), str(svg_path)]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    if proc.returncode != 0:
        raise SvgError(f'rsvg-convert failed: {proc.stderr.decode("utf-8", "replace")[:300]}')
    return out_png


def render_bytes(data: bytes, width: int) -> bytes:
    """PNG bytes of a sanitized copy; temporary files are removed."""
    with tempfile.TemporaryDirectory(prefix='brand-assets-') as tmp:
        src = Path(tmp) / 'in.svg'
        src.write_bytes(sanitize(data))
        return render(src, width, Path(tmp) / 'out.png').read_bytes()

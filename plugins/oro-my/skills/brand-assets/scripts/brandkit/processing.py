"""Appearance-changing operations, always on copies: SVG optimization, raster trim/background removal and
resizing, favicon set generation, vectorization, visual comparison and previews.

- When a raster original is smaller than a requested output, that output is skipped, not upscaled, unless
  the caller allows upscaling; an upscaled file is then named and recorded as such.
- When the favicon source is not roughly square, generation stops instead of squeezing a horizontal logo.
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import imaging, svgtools

try:
    from PIL import Image, ImageChops, ImageDraw, ImageStat
except ImportError:
    Image = None  # type: ignore

# OroCommerce 6.1/7.0 names: the favicons_widget prints favicon-96x96.png, favicon.svg, favicon.ico,
# apple-touch-icon.png and site.webmanifest, and the manifest lists the two web-app-manifest-*.png files.
# 16/32/48 feed favicon.ico and older browsers.
FAVICON_PNGS = [('favicon-16x16.png', 16), ('favicon-32x32.png', 32), ('favicon-48x48.png', 48),
                ('favicon-96x96.png', 96), ('apple-touch-icon.png', 180), ('web-app-manifest-192x192.png', 192),
                ('web-app-manifest-512x512.png', 512)]
THEME_LOGO_KEYS = ('logo', 'logo_small', 'logo_high_res')


class ProcessingError(Exception):
    pass


class DependencyError(ProcessingError):
    """A required external tool is not installed; the message carries the install command."""


def _load(path: Path, width_hint: int = 1024):
    data = path.read_bytes()
    fmt = imaging.sniff(data)
    if fmt is None:
        raise ProcessingError(f'{path}: unsupported or unrecognized format')
    return data, fmt, imaging.open_raster(data, fmt, width_hint).convert('RGBA')


def optimize(src: Path, out_dir: Path, widths: list, remove_background: bool, allow_upscale: bool, svgo: bool = True,
             png: bool = False) -> dict:
    """A genuine vector yields logo.svg only (PNG renders only when asked); a raster yields logo-<w>.png and logo.png."""
    imaging.require_pillow()
    out_dir.mkdir(parents=True, exist_ok=True)
    data, fmt, img = _load(src, max(widths))
    result: dict = {'source': str(src), 'outputs': [], 'skipped': [], 'warnings': []}
    if fmt == 'svg':
        info = svgtools.inspect(data)
        if info['isGenuineVector']:
            clean = svgtools.minify(svgtools.sanitize(data))
            target = out_dir / 'logo.svg'
            target.write_bytes(clean)
            if svgo and shutil.which('svgo'):
                proc = subprocess.run(['svgo', '--multipass', '-q', str(target)], capture_output=True, timeout=120)
                if proc.returncode != 0:
                    result['warnings'].append('svgo failed; kept the sanitized file')
            after = svgtools.inspect(target.read_bytes())
            if after['unsafe'] or after['externalReferences']:
                raise ProcessingError('sanitized SVG still carries unsafe content: ' + ', '.join(after['unsafe'] + after['externalReferences']))
            if after['dependsOnFonts']:
                result['warnings'].append('SVG uses <text>: it renders with whatever font the viewer has; convert text to paths in a vector editor')
            result['outputs'].append({'file': 'logo.svg', 'bytes': target.stat().st_size, 'origin': 'optimized-original'})
            if not png:
                return result
        else:
            result['warnings'].append('SVG is not a genuine vector (raster inside); no logo.svg written')
    work = img
    if remove_background:
        bg = imaging.uniform_background(work)
        if bg is None:
            result['warnings'].append('background not uniform at the corners: left as is')
        else:
            work = _remove_bg(work, bg)
            result['warnings'].append(f'removed uniform background {bg}: review edges on dark and light previews')
    box = imaging.trim_box(work)
    if box and box != (0, 0) + work.size:
        work = work.crop(box)
    native_w = work.size[0] if fmt not in ('svg', 'pdf', 'ai') else None
    for w in sorted(widths):
        if native_w is not None and w > native_w and not allow_upscale:
            result['skipped'].append({'width': w, 'reason': f'source is {native_w}px wide; not upscaled'})
            continue
        if native_w is None:  # vector: re-render at the exact width for crisp output
            work_w = _render_vector(data, fmt, w, remove_background)
        else:
            h = round(work.size[1] * w / work.size[0])
            work_w = work.resize((w, h), Image.LANCZOS)
        name = f'logo-{w}.png' if not (native_w and w > native_w) else f'logo-{w}-UPSCALED.png'
        work_w.save(out_dir / name, optimize=True)
        result['outputs'].append({'file': name, 'width': w, 'height': work_w.size[1],
                                  'origin': 'upscaled' if native_w and w > native_w else 'downscaled' if native_w else 'rendered-from-vector'})
    if native_w is not None and not any(o.get('width') for o in result['outputs']):
        work.save(out_dir / 'logo.png', optimize=True)
        result['outputs'].append({'file': 'logo.png', 'width': work.size[0], 'height': work.size[1], 'origin': 'trimmed-original'})
    else:
        best = max((o for o in result['outputs'] if o.get('width') and o['origin'] != 'upscaled'), key=lambda o: o['width'], default=None)
        if best:
            shutil.copyfile(out_dir / best['file'], out_dir / 'logo.png')
            result['outputs'].append({'file': 'logo.png', 'width': best['width'], 'height': best['height'], 'origin': best['origin']})
    return result


def _render_vector(data: bytes, fmt: str, width: int, remove_background: bool):
    img = imaging.open_raster(data, fmt, width).convert('RGBA')
    box = imaging.trim_box(img)
    if box:
        img = img.crop(box)
    if img.size[0] != width:
        img = img.resize((width, round(img.size[1] * width / img.size[0])), Image.LANCZOS)
    return img


def symbol(src: Path, out: Path, pick: str = 'auto', margin: float = 0.04) -> dict:
    """The brand mark cut out of a vector logo, still vector: the logo's own geometry, elements outside the mark
    removed, and a square viewBox around it.

    - When the logo is stacked (mark above wordmark), the top band is the mark; side by side, the left band.
    - The cut is decided on a rendering, so it follows what is visible, not the element order.
    """
    import copy
    import xml.etree.ElementTree as ET
    imaging.require_pillow()
    data = src.read_bytes()
    info = svgtools.inspect(data)
    if not info['isGenuineVector'] or not info['hasViewBox']:
        raise ProcessingError('symbol needs a genuine vector SVG with a viewBox')
    root = svgtools.parse(svgtools.sanitize(data))
    vb = [float(x) for x in root.get('viewBox').replace(',', ' ').split()]
    width = 1024
    full = Image.open(io.BytesIO(_render_root(root, width))).convert('RGBA').getchannel('A')
    scale = vb[2] / full.size[0]
    # Small gap threshold: the cut is made at the widest gap anyway, so a tight mark-to-wordmark gap still counts.
    rows = _bands([full.crop((0, y, full.size[0], y + 1)).getextrema()[1] > 16 for y in range(full.size[1])], 0.005)
    cols = _bands([full.crop((x, 0, x + 1, full.size[1])).getextrema()[1] > 16 for x in range(full.size[0])], 0.005)
    if pick == 'auto':
        pick = 'top' if len(rows) >= 2 else ('left' if len(cols) >= 2 else '')
    if pick == 'top' and len(rows) >= 2:
        top, bottom = _first_part(rows)
        region = full.crop((0, top, full.size[0], bottom + 1)).getbbox()
        box = (region[0], top + region[1], region[2], top + region[3])
    elif pick == 'left' and len(cols) >= 2:
        left, right = _first_part(cols)
        region = full.crop((left, 0, right + 1, full.size[1])).getbbox()
        box = (left + region[0], region[1], left + region[2], region[3])
    else:
        raise ProcessingError('no separate mark found: the logo has no empty band between a mark and the wordmark')
    leaves = [el for el in root.iter() if svgtools._local(el.tag) in svgtools.GEOMETRY]
    pristine = copy.deepcopy(root)
    outside = []
    for idx, leaf in enumerate(leaves):
        probe = copy.deepcopy(pristine)
        probe_leaves = [el for el in probe.iter() if svgtools._local(el.tag) in svgtools.GEOMETRY]
        parents = {c: p for p in probe.iter() for c in p}
        for j, other in enumerate(probe_leaves):
            if j != idx:
                parents[other].remove(other)
        bbox = Image.open(io.BytesIO(_render_root(probe, width))).getchannel('A').getbbox()
        inside = bbox and not (bbox[2] <= box[0] or bbox[0] >= box[2] or bbox[3] <= box[1] or bbox[1] >= box[3])
        if not inside:
            outside.append(leaf)
    parents = {c: p for p in root.iter() for c in p}
    for leaf in outside:
        parents[leaf].remove(leaf)
    removed = len(outside)
    x0, y0 = vb[0] + box[0] * scale, vb[1] + box[1] * scale
    w, h = (box[2] - box[0]) * scale, (box[3] - box[1]) * scale
    side = max(w, h) * (1 + 2 * margin)
    nx, ny = x0 + w / 2 - side / 2, y0 + h / 2 - side / 2
    fmt = svgtools._fmt
    root.set('viewBox', f'{fmt(nx)} {fmt(ny)} {fmt(side)} {fmt(side)}')
    root.set('width', fmt(side))
    root.set('height', fmt(side))
    for attr in ('id', 'data-name'):
        root.attrib.pop(attr, None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(svgtools.minify(ET.tostring(root, encoding='utf-8')))
    kept = svgtools.inspect(out.read_bytes())
    return {'file': str(out), 'source': str(src), 'pick': pick, 'viewBox': root.get('viewBox'),
            'geometryKept': kept['geometryElements'], 'geometryRemoved': removed, 'origin': 'extracted-symbol',
            'warnings': ['a symbol cut from the logo is a new brand asset: production use needs approval']}


def sized_svg(src: Path, out: Path, height: float, square: bool = False) -> dict:
    """A copy of a vector with its intrinsic size set: `height` px high, width from the viewBox (or equal, if square).

    Theme headers in OroCommerce show the logo at its own size (logo_small is 44x44 in the 7.0 default theme), so the
    width/height attributes decide the rendered size while the viewBox keeps the geometry.
    """
    import re
    import xml.etree.ElementTree as ET
    root = svgtools.parse(svgtools.sanitize(src.read_bytes()))
    vb = [float(x) for x in re.split(r'[\s,]+', (root.get('viewBox') or '').strip()) if x]
    if len(vb) != 4 or vb[2] <= 0 or vb[3] <= 0:
        raise ProcessingError(f'{src} has no usable viewBox')
    if square and abs(vb[2] - vb[3]) / max(vb[2], vb[3]) > 0.02:
        side = max(vb[2], vb[3])
        vb = [vb[0] - (side - vb[2]) / 2, vb[1] - (side - vb[3]) / 2, side, side]
        root.set('viewBox', ' '.join(svgtools._fmt(v) for v in vb))
    width = height * vb[2] / vb[3]
    root.set('width', svgtools._fmt(width))
    root.set('height', svgtools._fmt(height))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(svgtools.minify(ET.tostring(root, encoding='utf-8')))
    return {'file': str(out), 'width': round(width, 2), 'height': height, 'viewBox': root.get('viewBox')}


def short_name(name: str, limit: int = 12) -> str:
    """Whole words of the name that fit the home-screen label (about 12 characters), never a word cut in half."""
    out = ''
    for word in name.split():
        if len(out) + len(word) + (1 if out else 0) > limit:
            break
        out = f'{out} {word}'.strip()
    return out or name[:limit]


def _luminance(rgb: tuple) -> float:
    ch = [v / 255 for v in rgb]
    ch = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]


def contrast(a: tuple, b: tuple) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return round((la + 0.05) / (lb + 0.05), 2)


def svg_ink_colors(data: bytes) -> list:
    """The fill/stroke colours a logo SVG paints with (attributes, inline styles and <style> rules)."""
    import re
    text = data.decode('utf-8', 'replace')
    found = []
    for m in re.finditer(r'(?:fill|stroke)\s*[:=]\s*"?\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3}|rgb\([^)]*\))', text):
        v = m.group(1)
        if v.startswith('#'):
            v = v[1:]
            v = ''.join(c * 2 for c in v) if len(v) == 3 else v
            rgb = tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
        else:
            nums = [x.strip() for x in v[4:-1].split(',')]
            rgb = tuple(round(float(x[:-1]) * 2.55) if x.endswith('%') else int(float(x)) for x in nums[:3])
        if rgb not in found:
            found.append(rgb)
    return found


def header_fit(svg: Path, logo_height: float, padding_x: float, background: str | None) -> dict:
    """How a logo.svg sits in an OroCommerce header: the $logo-width it needs, and what will go wrong.

    - .logo is a flex box whose width comes from the image's own size, capped by max-width ($logo-width), and its
      horizontal padding counts toward that cap. The image is height: 100% / max-width: 100%.
    - So the SVG's own height must equal the header logo height, and $logo-width = ceil(height x aspect) + padding.
    """
    import math
    import re
    data = svg.read_bytes()
    info = svgtools.inspect(data)
    root = data.decode('utf-8', 'replace')[:600]
    vb = [float(x) for x in re.split(r'[\s,]+', (info['viewBox'] or '').strip()) if x] if info['viewBox'] else None
    aspect = (vb[2] / vb[3]) if vb and len(vb) == 4 else ((info['width'] or 0) / (info['height'] or 1))
    image_width = logo_height * aspect
    own_height = info['height']
    issues = []
    if own_height is None or abs(own_height - logo_height) > 0.5:
        issues.append(f'own height is {own_height}, not {logo_height}: the flex box sizes from it and squeezes or '
                      f'pads the logo; run optimize --height {logo_height:g}')
    if info['dependsOnFonts']:
        issues.append(f'{info["textElements"]} <text> element(s): an <img> SVG cannot use page fonts, the fallback '
                      'font changes the width and text past the viewBox is cut off; outline the text')
    result = {'svg': str(svg), 'aspect': round(aspect, 4), 'imageWidth': round(image_width, 2),
              'logoWidth': math.ceil(image_width) + padding_x, 'issues': issues, 'contrast': None}
    if background:
        bg = background.lstrip('#')
        bg_rgb = tuple(int(bg[i:i + 2], 16) for i in (0, 2, 4))
        inks = [c for c in svg_ink_colors(data) if c != bg_rgb]
        ratios = {'#%02x%02x%02x' % c: contrast(c, bg_rgb) for c in inks}
        result['contrast'] = ratios
        low = [k for k, v in ratios.items() if v < 3]
        if low:
            issues.append(f'colours {", ".join(low)} are under 3:1 on {background}: use the brand\'s variant for this '
                          'background (e.g. a white-text version on a dark header), keep the dark one for logo_high_res')
    return result


def theme_logo_files(optimized: Path) -> dict:
    """Which file each theme.yml logo key takes. logo_high_res (PDF documents) is the full logo, never the mark."""
    files = {}
    full = optimized / 'logo.svg' if (optimized / 'logo.svg').exists() else optimized / 'logo.png'
    if full.exists():
        files['logo'] = full.name
        files['logo_high_res'] = full.name
    small = optimized / 'logo-small.svg'
    files['logo_small'] = small.name if small.exists() else files.get('logo')
    return {k: v for k, v in files.items() if v}


def theme_snippet(optimized: Path, favicon_dir: Path, asset_base: str) -> str:
    """The theme.yml lines that wire the delivered files, for apply-logo / create-favicon to place."""
    base = asset_base.rstrip('/')
    lines = ['# Generated by brand-assets: logo, logo_small and logo_high_res, plus the favicon set.']
    for key in THEME_LOGO_KEYS:
        name = theme_logo_files(optimized).get(key)
        lines.append(f"{key}: '{base}/{name}'" if name else f'# {key}: not produced')
    if (favicon_dir / 'favicon.ico').exists():
        lines.append(f"icon: '{base}/favicons/favicon.ico'")
        lines.append(f"favicons_path: '{base}/favicons/'")
    return '\n'.join(lines) + '\n'


def _render_root(root, width: int) -> bytes:
    import xml.etree.ElementTree as ET
    return svgtools.render_bytes(ET.tostring(root, encoding='utf-8'), width)


def _first_part(bands: list, share: float = 0.6) -> tuple:
    """The mark: the bands before the first gap that is at least `share` of the widest one.

    - A mark with small gaps of its own (a helmet and its brim) stays whole, because those gaps are far narrower.
    - A stacked wordmark (VPG / force / sensors) is cut after its first line, even when a later line gap is wider.
    """
    gaps = [bands[i + 1][0] - bands[i][1] for i in range(len(bands) - 1)]
    widest = max(gaps)
    k = next(i for i, g in enumerate(gaps) if g >= widest * share)
    return bands[0][0], bands[k][1]


def _bands(flags: list, min_gap_ratio: float = 0.02) -> list:
    """Runs of True separated by gaps of at least min_gap_ratio of the length; small gaps are bridged."""
    gap = max(2, int(len(flags) * min_gap_ratio))
    bands, start, last = [], None, None
    for i, on in enumerate(flags):
        if on:
            if start is None:
                start = i
            elif i - last > gap:
                bands.append((start, last))
                start = i
            last = i
    if start is not None:
        bands.append((start, last))
    return bands


def _remove_bg(img, bg: tuple, tolerance: int = 12):
    """Makes pixels near the corner color transparent, with a soft edge proportional to the color distance."""
    rgba = img.convert('RGBA')
    solid = Image.new('RGB', rgba.size, bg)
    dist = ImageChops.difference(rgba.convert('RGB'), solid).convert('L')
    alpha = dist.point(lambda d: 0 if d <= tolerance else min(255, (d - tolerance) * 8))
    rgba.putalpha(ImageChops.multiply(alpha, rgba.getchannel('A')))
    return rgba


def favicon(src: Path, out_dir: Path, thresholds: dict, pad: bool, allow_upscale: bool, name: str, theme_color: str | None,
            touch_background: str = '#ffffff') -> dict:
    imaging.require_pillow()
    out_dir.mkdir(parents=True, exist_ok=True)
    data, fmt, img = _load(src, 1024)
    # A square canvas is an icon as designed, padding included; only a non-square source is trimmed and re-checked.
    if not (thresholds['squareAspectMin'] <= img.size[0] / img.size[1] <= thresholds['squareAspectMax']):
        box = imaging.trim_box(img)
        if box:
            img = img.crop(box)
    ratio = img.size[0] / img.size[1]
    result: dict = {'source': str(src), 'outputs': [], 'skipped': [], 'warnings': []}
    if not (thresholds['squareAspectMin'] <= ratio <= thresholds['squareAspectMax']):
        if not pad:
            raise ProcessingError(
                f'source aspect ratio {ratio:.2f} is not square: a horizontal logo would be distorted or unreadable. '
                'Use the brand symbol/icon as the source, or pass --pad to center it on a transparent square (needs approval).')
        result['warnings'].append(f'padded a {ratio:.2f} aspect source to a square: check readability at 16px')
    side = max(img.size)
    square = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    square.paste(img, ((side - img.size[0]) // 2, (side - img.size[1]) // 2))
    is_vector = fmt == 'svg' and svgtools.inspect(data)['isGenuineVector']
    native = None if is_vector or fmt in ('pdf', 'ai') else side
    for file_name, size in FAVICON_PNGS:
        if native is not None and size > native and not allow_upscale:
            result['skipped'].append({'file': file_name, 'reason': f'source is {native}px; not upscaled'})
            continue
        if is_vector:
            rendered = imaging.open_raster(data, 'svg', size * 4).convert('RGBA')
            rb = imaging.trim_box(rendered)
            rendered = rendered.crop(rb) if rb else rendered
            s = max(rendered.size)
            sq = Image.new('RGBA', (s, s), (0, 0, 0, 0))
            sq.paste(rendered, ((s - rendered.size[0]) // 2, (s - rendered.size[1]) // 2))
            icon = sq.resize((size, size), Image.LANCZOS)
        else:
            icon = square.resize((size, size), Image.LANCZOS)
        upscaled = native is not None and size > native
        if file_name == 'apple-touch-icon.png' and touch_background:
            # iOS fills transparency with black; the touch icon gets an opaque background and a 10% safe margin.
            rgb = tuple(int(touch_background.lstrip('#')[i:i + 2], 16) for i in (0, 2, 4))
            plate = Image.new('RGBA', (size, size), rgb + (255,))
            inner = round(size * 0.8)
            plate.alpha_composite(icon.resize((inner, inner), Image.LANCZOS), ((size - inner) // 2, (size - inner) // 2))
            icon = plate
        icon.save(out_dir / file_name, optimize=True)
        result['outputs'].append({'file': file_name, 'size': size, 'origin': 'upscaled' if upscaled else 'generated'})
    ico_sizes = [s for s in (16, 32, 48) if native is None or s <= native or allow_upscale]
    if ico_sizes:
        biggest = Image.open(out_dir / 'favicon-48x48.png') if (out_dir / 'favicon-48x48.png').exists() else square
        biggest.save(out_dir / 'favicon.ico', format='ICO', sizes=[(s, s) for s in ico_sizes])
        result['outputs'].append({'file': 'favicon.ico', 'sizes': ico_sizes, 'origin': 'generated'})
    if is_vector:
        (out_dir / 'favicon.svg').write_bytes(svgtools.minify(svgtools.sanitize(data)))
        result['outputs'].append({'file': 'favicon.svg', 'origin': 'optimized-original'})
        if not (thresholds['squareAspectMin'] <= ratio <= thresholds['squareAspectMax']):
            result['warnings'].append('favicon.svg keeps the source viewBox (not square); browsers letterbox it')
    else:
        result['skipped'].append({'file': 'favicon.svg', 'reason': 'no genuine vector source'})
    icons = [{'src': f, 'sizes': f'{s}x{s}', 'type': 'image/png'} for f, s in FAVICON_PNGS
             if f.startswith('web-app-manifest') and (out_dir / f).exists()]
    manifest = {'name': name, 'short_name': short_name(name), 'icons': icons, 'display': 'standalone'}
    if theme_color:
        manifest.update({'theme_color': theme_color, 'background_color': theme_color})
    (out_dir / 'site.webmanifest').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    result['outputs'].append({'file': 'site.webmanifest', 'origin': 'generated'})
    legibility = _small_size_detail(out_dir / 'favicon-16x16.png') if (out_dir / 'favicon-16x16.png').exists() else None
    if legibility is not None and legibility < 12:
        result['warnings'].append(f'16px icon has little contrast/detail (std dev {legibility:.1f}); it may be unreadable')
    result['smallSizeStdDev'] = legibility
    return result


def _small_size_detail(path: Path) -> float:
    img = Image.open(path).convert('RGBA')
    return min(_flat_std(img, (255, 255, 255)), _flat_std(img, (17, 17, 17)))


def _flat_std(img, bg) -> float:
    base = Image.new('RGBA', img.size, bg + (255,))
    base.alpha_composite(img)
    return ImageStat.Stat(base.convert('L')).stddev[0]


VECTORIZERS = {
    'vtracer': 'pip install vtracer  (or: cargo install vtracer)',
    'potrace': 'brew install potrace  /  apt install potrace  (single-color only)',
}


def vectorize(src: Path, out: Path, engine: str | None, colors: int | None = None, trace_size: int = 2000,
              smooth: float = 0.5, mode: str = 'polygon') -> dict:
    """Raster → SVG for a logo with flat colors. The result is a generated asset that needs human approval.

    - The raster is trimmed, upscaled for tracing only (so curves follow the shape, not the pixel grid), its alpha
      made binary and its colors snapped to the logo's few brand colors, then traced with vtracer (color) or
      potrace (one color).
    - The SVG keeps the source's proportions; the comparison with the source is part of the result.
    """
    imaging.require_pillow()
    data, fmt, img = _load(src)
    if fmt in imaging.VECTOR:
        raise ProcessingError(f'{src} is already {fmt}; vectorize only raster sources')
    box = imaging.trim_box(img)
    if box:
        img = img.crop(box)
    prepared, palette_used = _prepare_for_trace(img, colors, trace_size, smooth)
    with tempfile.TemporaryDirectory(prefix='brand-vec-') as tmp_dir:
        res = _trace(Path(tmp_dir), prepared, out, engine, img, mode)
    _set_intrinsic_size(out, prepared.size, img.size)
    res['svg'] = svgtools.inspect(out.read_bytes())
    res['palette'] = palette_used
    res['traceSize'] = list(prepared.size)
    res['sourceSize'] = list(img.size)
    cmp = res['comparison']
    if cmp['hashDistance'] > 8 or cmp['meanPixelDifference'] > 12:
        res['warnings'].append(f'traced shape differs from the source (hash distance {cmp["hashDistance"]}, '
                               f'mean pixel diff {cmp["meanPixelDifference"]}): review before use')
    return res


def _prepare_for_trace(img, colors: int | None, trace_size: int, smooth: float = 0.5):
    """A clean, high-resolution, flat-color version of the logo for tracing.

    - Brand colors are the logo's dominant colors minus the shades that are only one of them blended with the
      background (anti-aliasing): a thin red line gives red, not four pinks.
    - Each pixel of the smoothly upscaled image goes to the brand color it is a blend of, when that color covers at
      least half of it; otherwise it is background. Edges therefore follow the shape, not the blur.
    """
    from PIL import ImageFilter
    paper = imaging.uniform_background(img) or _paper_for(img)
    flat = Image.new('RGBA', img.size, paper + (255,))
    flat.alpha_composite(img.convert('RGBA'))
    flat = flat.convert('RGB')
    brand = _brand_colors(flat, paper, colors)
    scale = max(1.0, trace_size / max(flat.size))
    big = flat.resize((round(flat.size[0] * scale), round(flat.size[1] * scale)), Image.BICUBIC) if scale > 1 else flat
    if scale > 2:
        big = big.filter(ImageFilter.GaussianBlur(radius=scale * smooth))
    out = Image.new('RGBA', big.size, (0, 0, 0, 0))
    lut: dict = {}
    src_px, out_px = big.load(), out.load()
    for y in range(big.size[1]):
        for x in range(big.size[0]):
            c = src_px[x, y]
            key = (c[0] >> 2, c[1] >> 2, c[2] >> 2)
            hit = lut.get(key, False)
            if hit is False:
                hit = lut[key] = _classify(c, brand, paper)
            if hit is not None:
                out_px[x, y] = hit
    return out, ['#%02x%02x%02x' % b for b in brand]


def _paper_for(img) -> tuple:
    """A background for a transparent logo that is far from every ink: white for dark marks, black for a white
    wordmark (a logo variant for dark headers), magenta when the logo has both."""
    rgba = img.convert('RGBA').copy()
    rgba.thumbnail((300, 300))
    inks = [p[:3] for p in rgba.getdata() if p[3] >= 200]
    if not inks:
        return (255, 255, 255)
    strip = Image.new('RGB', (len(inks), 1))
    strip.putdata(inks)
    colors = [c for _, c in (strip.quantize(colors=8, method=Image.MEDIANCUT).convert('RGB').getcolors(64) or [])]
    dist = lambda a, b: sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5  # noqa: E731
    # White first: most marks were drawn on white and their anti-aliased edges blend toward it. Move off white
    # only when the logo itself has white (or near-white) ink, which white paper would erase.
    for paper in ((255, 255, 255), (0, 0, 0), (255, 0, 255), (0, 255, 0)):
        if all(dist(paper, c) > 60 for c in colors):
            return paper
    return (255, 0, 255)


def _classify(c, brand: list, paper: tuple):
    """The brand color this pixel is a ≥50% blend of (with the paper), or None for background."""
    best, best_err, best_t = None, None, 0.0
    for b in brand:
        d = [b[i] - paper[i] for i in range(3)]
        dd = sum(v * v for v in d) or 1
        t = min(1.0, max(0.0, sum((c[i] - paper[i]) * d[i] for i in range(3)) / dd))
        err = sum((paper[i] + t * d[i] - c[i]) ** 2 for i in range(3))
        if best_err is None or err < best_err:
            best, best_err, best_t = b, err, t
    return (tuple(best) + (255,)) if best is not None and best_t >= 0.5 else None


def _brand_colors(flat, paper: tuple, colors: int | None) -> list:
    small = flat.copy()
    small.thumbnail((400, 400))
    counts = small.quantize(colors=16, method=Image.MEDIANCUT).convert('RGB').getcolors(256) or []
    dist = lambda a, b: sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5  # noqa: E731
    ink = [(n, c) for n, c in sorted(counts, reverse=True) if dist(c, paper) > 40]
    total = sum(n for n, _ in ink) or 1
    chosen: list = []
    # Farthest from the paper first, so a pure color wins over its own blends.
    for n, c in sorted(ink, key=lambda nc: -dist(nc[1], paper)):
        if n / total < 0.002 or any(dist(c, k) < 45 or _is_blend(c, k, paper) for k in chosen):
            continue
        chosen.append(c)
    chosen.sort(key=lambda k: -sum(n for n, c in ink if dist(c, k) < 45 or _is_blend(c, k, paper)))
    chosen = chosen[:colors] if colors else chosen[:8]
    return [_purest(flat, k, paper) for k in chosen]


def _purest(flat, k: tuple, paper: tuple) -> tuple:
    """The real ink color behind a cluster center: the median of the pixels that are this color at full strength."""
    d = [k[i] - paper[i] for i in range(3)]
    dd = sum(v * v for v in d) or 1
    full = []
    for c in flat.getdata():
        t = sum((c[i] - paper[i]) * d[i] for i in range(3)) / dd
        if t >= 0.92 and sum((paper[i] + t * d[i] - c[i]) ** 2 for i in range(3)) ** 0.5 < 40:
            full.append(c)
    if len(full) < 4:
        return tuple(k)
    return tuple(sorted(px[i] for px in full)[len(full) // 2] for i in range(3))


def _is_blend(c, k, paper, tolerance: float = 28) -> bool:
    d = [k[i] - paper[i] for i in range(3)]
    dd = sum(v * v for v in d) or 1
    t = sum((c[i] - paper[i]) * d[i] for i in range(3)) / dd
    if not 0.05 < t < 0.95:
        return False
    return sum((paper[i] + t * d[i] - c[i]) ** 2 for i in range(3)) ** 0.5 < tolerance


def _set_intrinsic_size(out: Path, traced: tuple, source: tuple) -> None:
    """Traced coordinates stay at trace resolution; width/height report the source's size, viewBox keeps the shape."""
    import xml.etree.ElementTree as ET
    root = svgtools.parse(out.read_bytes())
    root.set('viewBox', f'0 0 {traced[0]} {traced[1]}')
    root.set('width', str(source[0]))
    root.set('height', str(source[1]))
    out.write_bytes(svgtools.minify(ET.tostring(root, encoding='utf-8')))


def _trace(tmp: Path, img, out: Path, engine: str | None, source_img=None, mode: str = 'polygon') -> dict:
    source_img = source_img or img
    engines = [engine] if engine else ['vtracer', 'potrace']
    for eng in engines:
        if eng == 'vtracer' and (shutil.which('vtracer') or _has_module('vtracer')):
            png = tmp / 'in.png'
            img.save(png)
            opts = dict(colormode='color', hierarchical='stacked', mode=mode, filter_speckle=8,
                         color_precision=8, layer_difference=8, corner_threshold=60, length_threshold=4.0,
                         max_iterations=10, splice_threshold=45, path_precision=2)
            if _has_module('vtracer'):
                import vtracer  # type: ignore
                vtracer.convert_image_to_svg_py(str(png), str(out), **opts)
                ok = out.exists()
            else:
                cmd = ['vtracer', '--input', str(png), '--output', str(out), '--colormode', 'color', '--hierarchical', 'stacked',
                       '--mode', mode, '--filter_speckle', '8', '--color_precision', '8', '--corner_threshold', '60',
                       '--splice_threshold', '45', '--path_precision', '2']
                ok = subprocess.run(cmd, capture_output=True, timeout=300).returncode == 0
            if ok:
                return _vector_result(out, 'vtracer', source_img)
        if eng == 'potrace' and shutil.which('potrace'):
            bmp = tmp / 'in.pbm'
            flat = Image.new('RGBA', img.size, (255, 255, 255, 255))
            flat.alpha_composite(img)
            flat.convert('L').point(lambda v: 0 if v < 128 else 255).convert('1').save(bmp)
            proc = subprocess.run(['potrace', '-s', '-o', str(out), str(bmp)], capture_output=True, timeout=300)
            if proc.returncode == 0:
                res = _vector_result(out, 'potrace', source_img)
                res['warnings'].append('potrace traces one color: brand colors are not preserved')
                return res
    hint = '; '.join(f'{k}: {v}' for k, v in VECTORIZERS.items())
    raise DependencyError(f'no vectorizer installed. Install one of — {hint}')


def _has_module(name: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(name) is not None


def _vector_result(out: Path, engine: str, source_img) -> dict:
    out.write_bytes(svgtools.minify(svgtools.sanitize(out.read_bytes())))
    info = svgtools.inspect(out.read_bytes())
    cmp = compare_images(source_img, imaging.open_raster(out.read_bytes(), 'svg', source_img.size[0]))
    return {'file': str(out), 'engine': engine, 'origin': 'generated', 'status': 'needs-review', 'svg': info,
            'comparison': cmp, 'warnings': ['automatically vectorized: needs human approval before production use']}


def compare_images(a, b) -> dict:
    """Shape, color and layout agreement of two renderings, both flattened on white at the same size."""
    imaging.require_pillow()
    ra, rb = a.size[0] / a.size[1], b.size[0] / b.size[1]
    size = (256, max(1, round(256 / ra)))
    fa = _fit(a, size)
    fb = _fit(b, size)
    diff = ImageChops.difference(fa, fb)
    mean = sum(ImageStat.Stat(diff).mean) / 3
    pa, pb = imaging.palette(a, 4), imaging.palette(b, 4)
    return {
        'hashDistance': imaging.hash_distance(imaging.dhash(a), imaging.dhash(b)),
        'meanPixelDifference': round(mean, 2),
        'aspectRatioA': round(ra, 4), 'aspectRatioB': round(rb, 4),
        'aspectRatioDelta': round(abs(ra - rb) / max(ra, rb), 4),
        'paletteA': pa, 'paletteB': pb,
        'paletteDistance': _palette_distance(pa, pb),
        '_diff': diff,
    }


def _fit(img, size):
    rgba = img.convert('RGBA')
    box = imaging.trim_box(rgba)
    if box:
        rgba = rgba.crop(box)
    rgba = rgba.resize(size, Image.LANCZOS)
    base = Image.new('RGBA', size, (255, 255, 255, 255))
    base.alpha_composite(rgba)
    return base.convert('RGB')


def _palette_distance(pa: list, pb: list) -> float | None:
    if not pa or not pb:
        return None
    rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))  # noqa: E731
    total = 0.0
    for color in pa:
        c = rgb(color)
        total += min(sum((c[i] - rgb(o)[i]) ** 2 for i in range(3)) ** 0.5 for o in pb)
    return round(total / len(pa), 1)


def compare(original: Path, candidate: Path, out_dir: Path) -> dict:
    _, _, a = _load(original)
    _, _, b = _load(candidate)
    result = compare_images(a, b)
    diff = result.pop('_diff')
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f'{original.stem}--vs--{candidate.stem}'
    diff_path = out_dir / f'{stem}-diff.png'
    diff.point(lambda v: min(255, v * 4)).save(diff_path)
    side = _side_by_side([_fit(a, (256, max(1, round(256 * a.size[1] / a.size[0])))), _fit(b, (256, max(1, round(256 * b.size[1] / b.size[0]))))])
    side.save(out_dir / f'{stem}-side-by-side.png')
    result.update({'original': str(original), 'candidate': str(candidate), 'diffImage': str(diff_path),
                   'sideBySide': str(out_dir / f'{stem}-side-by-side.png')})
    return result


def _side_by_side(images):
    h = max(i.size[1] for i in images)
    canvas = Image.new('RGB', (sum(i.size[0] for i in images) + 16 * (len(images) + 1), h + 32), (230, 230, 230))
    x = 16
    for img in images:
        canvas.paste(img, (x, 16))
        x += img.size[0] + 16
    return canvas


def preview(src: Path, out: Path) -> Path:
    """One sheet: light, dark and checkerboard backgrounds, plus 16/32px renderings."""
    imaging.require_pillow()
    data = src.read_bytes()
    fmt = imaging.sniff(data)
    img = imaging.open_raster(data, fmt, 512).convert('RGBA')
    img.thumbnail((240, 120), Image.LANCZOS)
    tile_w, tile_h = 260, 140
    sheet = Image.new('RGBA', (tile_w * 3 + 120, tile_h), (255, 255, 255, 255))
    bgs = [Image.new('RGBA', (tile_w, tile_h), (255, 255, 255, 255)), Image.new('RGBA', (tile_w, tile_h), (17, 17, 17, 255)), _checker(tile_w, tile_h)]
    for i, bg in enumerate(bgs):
        bg.alpha_composite(img, ((tile_w - img.size[0]) // 2, (tile_h - img.size[1]) // 2))
        sheet.paste(bg, (i * tile_w, 0))
    for j, s in enumerate((16, 32)):
        small = img.copy()
        small.thumbnail((s * 3, s), Image.LANCZOS)
        sheet.alpha_composite(small, (tile_w * 3 + 10, 20 + j * 50))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.convert('RGB').save(out)
    return out


def _checker(w: int, h: int, cell: int = 10):
    img = Image.new('RGBA', (w, h), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    for y in range(0, h, cell):
        for x in range(0, w, cell):
            if (x // cell + y // cell) % 2:
                draw.rectangle([x, y, x + cell - 1, y + cell - 1], fill=(204, 204, 204, 255))
    return img

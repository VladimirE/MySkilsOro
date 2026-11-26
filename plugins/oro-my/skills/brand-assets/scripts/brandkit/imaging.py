"""Format detection by file signature and measured image facts: dimensions, transparency, palette, hashes,
placeholder and upscale evidence.

- When a measurement cannot be made, its value stays None (unknown) rather than a guess.
- The upscale verdict is a heuristic and is reported with its score.
"""
from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
from pathlib import Path

from . import svgtools

try:
    from PIL import Image, ImageChops, ImageStat
    Image.MAX_IMAGE_PIXELS = 80_000_000  # decompression-bomb guard
except ImportError:  # reported by `doctor`
    Image = None  # type: ignore

MIME = {
    'png': 'image/png', 'jpeg': 'image/jpeg', 'gif': 'image/gif', 'bmp': 'image/bmp', 'tiff': 'image/tiff',
    'ico': 'image/vnd.microsoft.icon', 'webp': 'image/webp', 'avif': 'image/avif', 'svg': 'image/svg+xml',
    'pdf': 'application/pdf', 'eps': 'application/postscript', 'ai': 'application/postscript',
}
RASTER = {'png', 'jpeg', 'gif', 'bmp', 'tiff', 'ico', 'webp', 'avif'}
VECTOR = {'svg', 'pdf', 'eps', 'ai'}
EXT = {'jpeg': 'jpg'}


def require_pillow() -> None:
    if Image is None:
        raise SystemExit('Pillow is required: python3 -m pip install --user pillow')


def sniff(data: bytes) -> str | None:
    """The real format from the file signature, ignoring the URL, extension and Content-Type."""
    head = data[:64]
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if head.startswith(b'\xff\xd8\xff'):
        return 'jpeg'
    if head[:6] in (b'GIF87a', b'GIF89a'):
        return 'gif'
    if head.startswith(b'BM'):
        return 'bmp'
    if head[:4] in (b'II*\x00', b'MM\x00*'):
        return 'tiff'
    if head[:4] == b'\x00\x00\x01\x00':
        return 'ico'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    if head[4:8] == b'ftyp' and head[8:12] in (b'avif', b'avis'):
        return 'avif'
    if head.startswith(b'%PDF'):
        return 'ai' if b'Illustrator' in data[:4096] else 'pdf'
    if head.startswith(b'%!PS-Adobe') or head[:4] == b'\xc5\xd0\xd3\xc6':
        return 'ai' if b'Adobe Illustrator' in data[:2048] and b'EPSF' not in data[:64] else 'eps'
    text = data[:4096].lstrip(b'\xef\xbb\xbf \t\r\n').lower()
    if b'<svg' in text and not text.startswith(b'<!doctype html') and not text.startswith(b'<html'):
        return 'svg'
    return None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_raster(data: bytes, fmt: str, width_hint: int = 512):
    """A Pillow image for any analyzable format; vectors are rendered for measurement only."""
    require_pillow()
    if fmt == 'svg':
        return Image.open(io.BytesIO(svgtools.render_bytes(data, width_hint))).convert('RGBA')
    if fmt in ('pdf', 'ai'):
        return _pdf_first_page(data, width_hint)
    if fmt == 'eps':
        return _eps(data)
    img = Image.open(io.BytesIO(data))
    if fmt == 'ico':
        sizes = sorted(img.info.get('sizes') or [img.size], key=lambda s: s[0] * s[1])
        try:
            img = img.ico.getimage(sizes[-1])  # type: ignore[attr-defined]
        except Exception:
            pass
    img.load()
    return img


def _eps(data: bytes):
    tool = shutil.which('gs')
    if not tool:
        raise ValueError('EPS needs Ghostscript to render (brew install ghostscript / apt install ghostscript)')
    proc = subprocess.run([tool, '-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-dEPSCrop', '-sDEVICE=pngalpha', '-r300',
                           '-sOutputFile=-', '-'], input=data, capture_output=True, timeout=120)
    if proc.returncode != 0 or not proc.stdout.startswith(b'\x89PNG'):
        raise ValueError(f'ghostscript failed: {proc.stderr.decode("utf-8", "replace")[:200]}')
    return Image.open(io.BytesIO(proc.stdout)).convert('RGBA')


def _pdf_first_page(data: bytes, width: int):
    tool = shutil.which('pdftocairo')
    if not tool:
        raise ValueError('pdftocairo not found (brew install poppler / apt install poppler-utils)')
    proc = subprocess.run([tool, '-png', '-singlefile', '-f', '1', '-l', '1', '-scale-to', str(width), '-', '-'],
                          input=data, capture_output=True, timeout=60)
    if proc.returncode != 0 or not proc.stdout:
        raise ValueError(f'pdftocairo failed: {proc.stderr.decode("utf-8", "replace")[:200]}')
    return Image.open(io.BytesIO(proc.stdout)).convert('RGBA')


def ico_sizes(data: bytes) -> list[list[int]]:
    require_pillow()
    img = Image.open(io.BytesIO(data))
    return sorted([list(s) for s in img.info.get('sizes', [img.size])], key=lambda s: s[0])


def ico_frames(data: bytes) -> list:
    """Every resolution stored in an ICO, largest first."""
    require_pillow()
    img = Image.open(io.BytesIO(data))
    frames = []
    for size in sorted(img.info.get('sizes', [img.size]), key=lambda s: -s[0]):
        try:
            frame = img.ico.getimage(size)  # type: ignore[attr-defined]
            frames.append(frame)
        except Exception:
            continue
    return frames


def has_transparency(img) -> bool | None:
    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
        alpha = img.convert('RGBA').getchannel('A')
        return alpha.getextrema()[0] < 255
    if img.mode in ('RGB', 'L', 'CMYK', 'YCbCr', 'I', 'F', '1'):
        return False
    return None


def _flatten(img, background=(255, 255, 255)):
    rgba = img.convert('RGBA')
    base = Image.new('RGBA', rgba.size, background + (255,))
    base.alpha_composite(rgba)
    return base.convert('RGB')


def dhash(img, bits: int = 8) -> str:
    """64-bit difference hash of the image flattened on white; robust to scaling and recompression."""
    grey = _flatten(img).convert('L').resize((bits + 1, bits), Image.LANCZOS)
    px = list(grey.getdata())
    value = 0
    for row in range(bits):
        for col in range(bits):
            value = (value << 1) | (px[row * (bits + 1) + col] > px[row * (bits + 1) + col + 1])
    return f'{value:0{bits * bits // 4}x}'


def hash_distance(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count('1')


def palette(img, size: int) -> list[str]:
    """Dominant opaque colors, most frequent first."""
    rgba = img.convert('RGBA')
    rgba.thumbnail((128, 128))
    opaque = [p[:3] for p in rgba.getdata() if p[3] >= 128]
    if not opaque:
        return []
    strip = Image.new('RGB', (len(opaque), 1))
    strip.putdata(opaque)
    quant = strip.quantize(colors=size, method=Image.MEDIANCUT)
    pal = quant.getpalette()
    counts = sorted(quant.getcolors() or [], reverse=True)
    return ['#%02x%02x%02x' % tuple(pal[i * 3:i * 3 + 3]) for _, i in counts[:size]]


def grey_stddev(img) -> float:
    """Spread on a white and on a dark background; the larger one, so a white-on-transparent mark is not blank."""
    return max(ImageStat.Stat(_flatten(img, bg).convert('L')).stddev[0] for bg in ((255, 255, 255), (17, 17, 17)))


def upscale_score(img) -> float | None:
    """Mean abs difference after a 2x down-and-up round trip; near zero means no detail finer than half the size."""
    w, h = img.size
    if w < 64 or h < 64:
        return None
    grey = _flatten(img).convert('L')
    half = grey.resize((max(1, w // 2), max(1, h // 2)), Image.LANCZOS).resize((w, h), Image.LANCZOS)
    return round(ImageStat.Stat(ImageChops.difference(grey, half)).mean[0], 3)


def trim_box(img, tolerance: int = 8):
    """Bounding box of content: non-transparent pixels, or pixels that differ from the corner color."""
    rgba = img.convert('RGBA')
    if has_transparency(rgba):
        return rgba.getchannel('A').point(lambda a: 255 if a > tolerance else 0).getbbox()
    rgb = rgba.convert('RGB')
    corner = rgb.getpixel((0, 0))
    bg = Image.new('RGB', rgb.size, corner)
    diff = ImageChops.difference(rgb, bg).convert('L').point(lambda v: 255 if v > tolerance else 0)
    return diff.getbbox()


def uniform_background(img, tolerance: int = 6) -> tuple | None:
    """The background color when all four corners share it, else None."""
    rgb = img.convert('RGBA')
    w, h = rgb.size
    corners = [rgb.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    if any(c[3] < 255 for c in corners):
        return None
    ref = corners[0]
    if all(max(abs(c[i] - ref[i]) for i in range(3)) <= tolerance for c in corners):
        return ref[:3]
    return None


def analyze_bytes(data: bytes, thresholds: dict) -> dict:
    """Every measurable fact the metadata contract asks for; unknowns stay None."""
    fmt = sniff(data)
    facts: dict = {
        'format': fmt, 'mimeType': MIME.get(fmt) if fmt else None, 'fileSize': len(data), 'sha256': sha256(data),
        'width': None, 'height': None, 'aspectRatio': None, 'classification': None, 'isGenuineVector': None,
        'transparency': None, 'palette': None, 'dhash': None, 'upscaleScore': None, 'isUpscaled': None,
        'isBlank': None, 'icoSizes': None, 'svg': None, 'problems': [],
    }
    if fmt is None:
        facts['problems'].append('unrecognized or unsupported file signature')
        return facts
    facts['classification'] = 'vector' if fmt in VECTOR else 'raster'
    if fmt == 'svg':
        try:
            info = svgtools.inspect(data)
        except svgtools.SvgError as err:
            facts['problems'].append(f'invalid SVG: {err}')
            return facts
        facts['svg'] = info
        facts['isGenuineVector'] = info['isGenuineVector']
        facts['width'], facts['height'] = info['width'], info['height']
        if info['isRasterWrapped']:
            facts['problems'].append('raster image wrapped in an SVG container')
        if info['unsafe']:
            facts['problems'].append('unsafe SVG content: ' + ', '.join(info['unsafe']))
    elif fmt in ('pdf', 'ai'):
        facts['isGenuineVector'] = _pdf_has_vector(data)
    elif fmt == 'eps':
        facts['isGenuineVector'] = None
    if fmt == 'ico':
        try:
            facts['icoSizes'] = ico_sizes(data)
        except Exception as err:  # corrupted ICO
            facts['problems'].append(f'corrupted ICO: {err}')
            return facts
    try:
        img = open_raster(data, fmt)
    except Exception as err:
        facts['problems'].append(f'cannot decode: {err}')
        return facts
    if facts['classification'] == 'raster':
        facts['width'], facts['height'] = img.size
        facts['transparency'] = has_transparency(img)
        score = upscale_score(img)
        facts['upscaleScore'] = score
        if score is not None:
            facts['isUpscaled'] = True if score < thresholds['upscaledBelow'] else (False if score > thresholds['nativeAbove'] else None)
    else:
        facts['transparency'] = has_transparency(img)
        if facts['width'] is None:
            facts['width'], facts['height'] = img.size
    if facts['width'] and facts['height']:
        facts['aspectRatio'] = round(facts['width'] / facts['height'], 4)
    facts['palette'] = palette(img, thresholds['paletteSize'])
    facts['dhash'] = dhash(img)
    facts['isBlank'] = grey_stddev(img) < thresholds['blankStdDev']
    return facts


def _pdf_has_vector(data: bytes) -> bool | None:
    """A PDF whose first page is only embedded images is not a vector source."""
    tool = shutil.which('pdfimages')
    svg_tool = shutil.which('pdftocairo')
    if not tool or not svg_tool:
        return None
    proc = subprocess.run([svg_tool, '-svg', '-f', '1', '-l', '1', '-', '-'], input=data, capture_output=True, timeout=60)
    if proc.returncode != 0:
        return None
    try:
        info = svgtools.inspect(proc.stdout)
    except svgtools.SvgError:
        return None
    return info['geometryElements'] > 0 and not info['isRasterWrapped']


def pdf_to_svg(data: bytes, page: int = 1) -> bytes:
    tool = shutil.which('pdftocairo')
    if not tool:
        raise ValueError('pdftocairo not found (brew install poppler / apt install poppler-utils)')
    proc = subprocess.run([tool, '-svg', '-f', str(page), '-l', str(page), '-', '-'], input=data, capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise ValueError(f'pdftocairo -svg failed: {proc.stderr.decode("utf-8", "replace")[:200]}')
    return proc.stdout


def ext_for(fmt: str) -> str:
    return EXT.get(fmt, fmt)


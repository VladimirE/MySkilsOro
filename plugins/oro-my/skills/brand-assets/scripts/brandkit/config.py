"""Defaults for providers, quality thresholds and output sizes, overridable by a JSON config file."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

VERSION = '0.1.0'

DEFAULTS: dict = {
    'providers': {
        'website': {'enabled': True, 'priority': 100},
        'brandfetch': {'enabled': True, 'priority': 90},
        'logo-dev': {'enabled': True, 'priority': 85},
        'seeklogo': {'enabled': True, 'priority': 60},
        'worldvectorlogo': {'enabled': True, 'priority': 60},
        'svgrepo': {'enabled': True, 'priority': 50},
        'google-images': {'enabled': True, 'priority': 50},
        'google-favicon': {'enabled': True, 'priority': 40},
        'duckduckgo-icons': {'enabled': True, 'priority': 40},
    },
    'thresholds': {
        # A raster logo at least this wide (actual pixels) counts as high resolution.
        'highResLogoWidth': 512,
        # Upscale check: mean abs difference (0-255) after a 2x down-and-up round trip.
        # Below `upscaledBelow` -> likely upscaled; above `nativeAbove` -> native detail; between -> unknown.
        'upscaledBelow': 0.6,
        'nativeAbove': 1.5,
        # Images with less spread than this (grey-level std dev) are treated as blank.
        'blankStdDev': 2.0,
        # dHash Hamming distance (of 64 bits) at or below which two assets are perceptual duplicates.
        'duplicateHashDistance': 6,
        # Favicon source aspect ratio accepted without padding.
        'squareAspectMin': 0.8,
        'squareAspectMax': 1.25,
        # SVG files above this size get flagged for optimization review.
        'svgWarnBytes': 200000,
        # Colors per palette.
        'paletteSize': 6,
        # Perceptual hashes (hex) of known placeholder icons. Defaults: the stock OroCommerce storefront favicons
        # (5.x favicon.ico; 7.0 favicon.ico/.svg/96px; 7.0 apple-touch and web-app-manifest icons), which a
        # storefront that never got its own icon still serves from the brand's domain.
        'placeholderHashes': ['3170e2c69eb8f071', '31f0c6868e9cf072', '324d9e3b23864d22'],
    },
    'logoWidths': [256, 512, 1024, 2048],
    'network': {
        'timeoutSeconds': 15,
        'maxBytes': 15 * 1024 * 1024,
        'perHostDelaySeconds': 1.0,
        'userAgent': f'brand-assets-toolkit/{VERSION}',
        'maxWorkers': 4,
    },
}

ENV_KEYS = {
    'brandfetch': ['BRANDFETCH_API_KEY'],
    'logo-dev': ['LOGO_DEV_SECRET_KEY'],
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: str | None) -> dict:
    """Defaults, then `.brand-assets.json` in the working directory, then an explicit --config file."""
    cfg = copy.deepcopy(DEFAULTS)
    candidates = [Path('.brand-assets.json')] + ([Path(path)] if path else [])
    for candidate in candidates:
        if candidate.is_file():
            try:
                cfg = _merge(cfg, json.loads(candidate.read_text(encoding='utf-8')))
            except json.JSONDecodeError as err:
                raise SystemExit(f'config {candidate}: invalid JSON ({err})')
        elif path and candidate == Path(path):
            raise SystemExit(f'config {path}: file not found')
    return cfg


def env(name: str) -> str | None:
    value = os.environ.get(name, '').strip()
    return value or None

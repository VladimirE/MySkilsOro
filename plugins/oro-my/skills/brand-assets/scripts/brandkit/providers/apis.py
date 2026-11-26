"""Brand identity platforms reached through their server-side APIs (Brandfetch, Logo.dev).

- When only the provider's browser CDN would serve the image, the candidate is kept reference-only: both
  Brandfetch's Logo API and Logo.dev's img CDN forbid fetching from scripts (see references/providers.md).
"""
from __future__ import annotations

import json
import urllib.parse
from datetime import datetime, timedelta, timezone

from .. import store
from ..net import FetchError
from .base import Provider, ProviderResult

BF_TYPES = {'logo': 'logo', 'symbol': 'symbol', 'icon': 'icon', 'other': 'unknown'}


class BrandfetchProvider(Provider):
    id = 'brandfetch'
    name = 'Brandfetch Brand API'
    kind = 'brand-platform'
    website = 'https://brandfetch.com/developers'
    env_keys = ('BRANDFETCH_API_KEY',)
    terms = ('Brand API data and linked images may be stored for at most 30 days, then refreshed or deleted; no '
             'redistribution or resale; the license does not cover the logos themselves (trademark owner). '
             'The Logo API CDN (cdn.brandfetch.io, client id) is hotlink-only and is never fetched by this tool. '
             'Free tier: 100 Brand API calls, one-time.')
    download_policy = 'cache-limited'
    vector_capable = True

    def availability(self, ctx, env):
        if ctx is not None and not ctx.domain:
            return 'skipped', 'needs a domain'
        return super().availability(ctx, env)

    def discover(self, ctx, fetcher, env) -> ProviderResult:
        url = f'https://api.brandfetch.io/v2/brands/domain/{urllib.parse.quote(ctx.domain)}'
        try:
            resp = fetcher.get(url, {'Authorization': f'Bearer {env["BRANDFETCH_API_KEY"]}', 'Accept': 'application/json'})
        except FetchError as err:
            return ProviderResult(self.id, 'error', message=str(err))
        bf_error = resp.headers.get('x-bf-error')
        if bf_error == 'brand_not_found' or resp.status == 404:
            return ProviderResult(self.id, 'empty', message='brand not found')
        if resp.status != 200 or bf_error:
            return ProviderResult(self.id, 'error', message=f'HTTP {resp.status} {bf_error or ""}'.strip())
        try:
            data = json.loads(resp.body)
        except json.JSONDecodeError:
            return ProviderResult(self.id, 'error', message='response is not JSON')
        expires = (datetime.now(timezone.utc) + timedelta(days=30)).replace(microsecond=0).isoformat()
        cands = []
        for logo in data.get('logos') or []:
            for fmt in logo.get('formats') or []:
                if not fmt.get('src'):
                    continue
                cand = store.new_candidate(
                    provider_id=self.id, source_url=fmt['src'], asset_type=BF_TYPES.get(logo.get('type'), 'unknown'),
                    discoveryPageUrl=f'https://brandfetch.com/{ctx.domain}', officialStatus='unverified',
                    licenseStatus='restricted', licenseNote='Brandfetch terms: cache ≤30 days, no redistribution',
                    downloadPolicy=self.download_policy, cacheExpiresAt=expires, sourceReliability='brand-platform',
                    originalWidth=fmt.get('width'), originalHeight=fmt.get('height'))
                cand['variant'] = logo.get('theme')
                cand['notes'].append(f'Brandfetch {logo.get("type")} / {logo.get("theme")} / {fmt.get("format")}'
                                     + (' (brand claimed by owner)' if data.get('claimed') else ''))
                cands.append(cand)
        brand = {'name': data.get('name'), 'claimed': data.get('claimed'), 'qualityScore': data.get('qualityScore'),
                 'colors': data.get('colors'), 'fonts': data.get('fonts')}
        return ProviderResult(self.id, 'ok' if cands else 'empty', cands, brand_data=brand)


def _image_urls(node, path='') -> list[tuple[str, str]]:
    """Every http(s) string in a JSON tree whose key or value suggests an image, with its JSON path."""
    out = []
    if isinstance(node, dict):
        for key, value in node.items():
            out += _image_urls(value, f'{path}.{key}')
    elif isinstance(node, list):
        for i, value in enumerate(node):
            out += _image_urls(value, f'{path}[{i}]')
    elif isinstance(node, str) and node.startswith('http') and any(
            k in (path + node).lower() for k in ('logo', 'icon', 'symbol', '.svg', '.png', 'image')):
        out.append((node, path))
    return out


class LogoDevProvider(Provider):
    id = 'logo-dev'
    name = 'Logo.dev'
    kind = 'logo-api'
    website = 'https://www.logo.dev/'
    env_keys = ('LOGO_DEV_SECRET_KEY',)
    terms = ('img.logo.dev must be loaded in users\' browsers, not fetched by scripts or crawlers; storing logos '
             'requires the self-hosting route of the API (secret key). Free Community plan used commercially '
             '(client work included) requires a public "Logos provided by Logo.dev" link. CDN max size 800px; '
             'missing logos return a generated monogram with HTTP 200 unless fallback=404. Replaces Clearbit.')
    download_policy = 'reference-only'

    def discover(self, ctx, fetcher, env) -> ProviderResult:
        headers = {'Authorization': f'Bearer {env["LOGO_DEV_SECRET_KEY"]}', 'Accept': 'application/json'}
        domain = ctx.domain
        try:
            if not domain and ctx.names:
                resp = fetcher.get('https://api.logo.dev/v2/search?' + urllib.parse.urlencode({'q': ctx.names[0], 'limit': 5}), headers)
                if resp.status != 200:
                    return ProviderResult(self.id, 'error', message=f'search HTTP {resp.status}')
                hits = json.loads(resp.body).get('data') or []
                return ProviderResult(self.id, 'ok' if hits else 'empty', message='name search only: pick a domain and re-run',
                                      brand_data={'searchResults': [{'name': h.get('name'), 'domain': h.get('domain')} for h in hits]})
            resp = fetcher.get('https://api.logo.dev/v2/brands?' + urllib.parse.urlencode({'domain': domain}), headers)
        except (FetchError, json.JSONDecodeError) as err:
            return ProviderResult(self.id, 'error', message=str(err))
        if resp.status == 404:
            return ProviderResult(self.id, 'empty', message='brand not found')
        if resp.status != 200:
            return ProviderResult(self.id, 'error', message=f'HTTP {resp.status}')
        try:
            data = json.loads(resp.body)
        except json.JSONDecodeError:
            return ProviderResult(self.id, 'error', message='response is not JSON')
        cands = []
        for url, path in _image_urls(data):
            cand = store.new_candidate(
                provider_id=self.id, source_url=url,
                asset_type='symbol' if 'symbol' in path.lower() else ('icon' if 'icon' in path.lower() else 'logo'),
                discoveryPageUrl=f'https://www.logo.dev/', officialStatus='unverified', licenseStatus='restricted',
                licenseNote='Logo.dev fair use: no script fetching of the CDN; attribution on the free plan',
                downloadPolicy=self.download_policy, sourceReliability='logo-api')
            cand['notes'].append(f'from response field {path}; open in a browser to review')
            cands.append(cand)
        return ProviderResult(self.id, 'ok' if cands else 'empty', cands,
                              brand_data={k: data.get(k) for k in ('name', 'domain', 'colors') if isinstance(data, dict)})

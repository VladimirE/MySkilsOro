"""Favicon CDN providers (Google, DuckDuckGo): unofficial, best-effort discovery.

- When the service answers with anything but HTTP 200, or a tiny default icon for a large request, the
  candidate is rejected later as a placeholder.
"""
from __future__ import annotations

import urllib.parse

from .. import store
from ..net import FetchError
from .base import Provider, ProviderResult


class _FaviconCdn(Provider):
    kind = 'favicon-cdn'
    favicon_only = True
    terms = 'Undocumented public endpoint; no stated terms or SLA. Best effort, never the only source.'

    def availability(self, ctx, env):
        if ctx is not None and not ctx.domain:
            return 'skipped', 'needs a domain'
        return 'ok', None

    def _get(self, url: str, ctx, fetcher, requested: int | None):
        resp = fetcher.get(url)
        cand = store.new_candidate(provider_id=self.id, source_url=url, asset_type='favicon',
                                   officialStatus='third-party', sourceReliability='favicon-cdn',
                                   requestedWidth=requested, requestedHeight=requested, httpStatus=resp.status)
        cand['_body'] = resp.body
        return cand


class GoogleFaviconProvider(_FaviconCdn):
    id = 'google-favicon'
    name = 'Google favicon service'
    website = 'https://www.google.com/s2/favicons'
    SIZES = (256, 128, 64)

    def discover(self, ctx, fetcher, env) -> ProviderResult:
        cands, errors = [], []
        for size in self.SIZES:
            url = 'https://www.google.com/s2/favicons?' + urllib.parse.urlencode({'domain': ctx.domain, 'sz': size})
            try:
                cands.append(self._get(url, ctx, fetcher, size))
            except FetchError as err:
                errors.append(str(err))
        if not cands:
            return ProviderResult(self.id, 'error', message='; '.join(errors))
        return ProviderResult(self.id, 'ok', cands, message='; '.join(errors) or None)


class DuckDuckGoIconsProvider(_FaviconCdn):
    id = 'duckduckgo-icons'
    name = 'DuckDuckGo icons'
    website = 'https://icons.duckduckgo.com/'

    def discover(self, ctx, fetcher, env) -> ProviderResult:
        url = f'https://icons.duckduckgo.com/ip3/{urllib.parse.quote(ctx.domain)}.ico'
        try:
            cand = self._get(url, ctx, fetcher, None)
        except FetchError as err:
            return ProviderResult(self.id, 'error', message=str(err))
        cand['extractIcoFrames'] = True
        return ProviderResult(self.id, 'ok', [cand])

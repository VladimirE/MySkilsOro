"""Sources searched by the agent's web research rather than by this tool: vector logo repositories and image
search. The CLI emits their queries; the agent registers each URL it judges relevant with `register`.

- These sites offer no API for this use, and their terms restrict automated scraping; a person or the agent
  opens the page, reads its license note, and registers the single file URL.
"""
from __future__ import annotations

from .base import Provider, ProviderResult


class _Delegated(Provider):
    kind = 'repository'
    vector_capable = True
    site: str = ''

    def availability(self, ctx, env):
        return 'delegated', 'run the queries with web research, then `register` each relevant file'

    def queries(self, ctx) -> list[str]:
        names = ctx.names or [ctx.domain]
        return [f'site:{self.site} "{n}"' for n in names] + ([f'site:{self.site} "{ctx.domain}"'] if ctx.domain else [])

    def discover(self, ctx, fetcher, env) -> ProviderResult:
        return ProviderResult(self.id, 'delegated', queries=self.queries(ctx),
                              message='third-party repository: every file is an unverified candidate')


class SeekLogoProvider(_Delegated):
    id, name, site, website = 'seeklogo', 'SeekLogo', 'seeklogo.com', 'https://seeklogo.com/'
    terms = 'User-uploaded logos; trademark of the owner; check the page note. No automated scraping.'


class WorldVectorLogoProvider(_Delegated):
    id, name, site, website = 'worldvectorlogo', 'Worldvectorlogo', 'worldvectorlogo.com', 'https://worldvectorlogo.com/'
    terms = 'User-uploaded logos; trademark of the owner. No automated scraping.'


class SvgRepoProvider(_Delegated):
    id, name, site, website = 'svgrepo', 'SVG Repo', 'svgrepo.com', 'https://www.svgrepo.com/'
    terms = 'Per-file license shown on each page (e.g. CC0, MIT, "Logo" for trademarks); record it on register.'


class ImageSearchProvider(_Delegated):
    id, name, website = 'google-images', 'Image search (agent web search)', None
    kind = 'image-search'
    terms = 'Search results point to third-party pages; each hit is unverified until reviewed.'

    def queries(self, ctx) -> list[str]:
        out = []
        for n in ctx.names:
            out += [f'"{n}" logo filetype:svg', f'"{n}" vector logo', f'"{n}" logo transparent PNG',
                    f'"{n}" logo brand guidelines', f'"{n}" media kit', f'"{n}" brand assets',
                    f'"{n}" logo filetype:pdf', f'"{n}" logo filetype:eps', f'"{n}" logo 1024px']
        if ctx.domain:
            out += [f'"{ctx.domain}" logo SVG', f'site:brandfetch.com "{ctx.domain}"',
                    f'site:{ctx.domain} filetype:svg', f'site:{ctx.domain} filetype:pdf']
        return out


class ClearbitProvider(Provider):
    id, name, website = 'clearbit', 'Clearbit Logo API', 'https://clearbit.com/logo'
    kind = 'logo-api'
    deprecated = True
    terms = 'Discontinued on 2025-12-01 (clearbit.com/logo). Never called; use logo-dev instead.'

    def availability(self, ctx, env):
        return 'deprecated', 'discontinued 2025-12-01; replaced by logo-dev'

    def discover(self, ctx, fetcher, env) -> ProviderResult:
        return ProviderResult(self.id, 'deprecated', message=self.terms)

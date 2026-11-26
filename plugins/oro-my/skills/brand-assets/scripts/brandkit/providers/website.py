"""Scans a storefront or corporate page for the brand's own assets: header logo images and inline SVG,
icon links, the web manifest, Open Graph images and schema.org Organization logos.

- When the asset is served from the brand's own domain (or a domain the caller lists as corporate), it is
  marked official-verified; a CDN-hosted asset referenced by the page stays unverified until reviewed.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from html.parser import HTMLParser

from .. import store
from ..net import FetchError
from .base import DiscoveryContext, Provider, ProviderResult

LOGO_HINT = re.compile(r'logo|brand|site-?mark|wordmark', re.I)


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, dict]] = []
        self.images: list[dict] = []
        self.metas: dict[str, str] = {}
        self.jsonld: list[str] = []
        self.inline_svgs: list[str] = []
        self._ctx: list[str] = []  # class/id/aria of open ancestors, for logo hints
        self._svg_depth = 0
        self._svg_buf: list[str] = []
        self._svg_hint = False
        self._in_jsonld = False
        self._jsonld_buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or '') for k, v in attrs}
        hint = ' '.join([a.get('class', ''), a.get('id', ''), a.get('aria-label', ''), a.get('alt', ''), a.get('title', '')])
        if self._svg_depth:
            self._svg_depth += 1
            self._svg_buf.append(self.get_starttag_text() or '')
            return
        if tag == 'svg' and (LOGO_HINT.search(hint) or any(LOGO_HINT.search(c) for c in self._ctx[-4:])):
            self._svg_depth, self._svg_buf, self._svg_hint = 1, [self.get_starttag_text() or ''], True
            return
        if tag == 'link':
            self.links.append((a.get('rel', '').lower(), a))
        elif tag == 'meta':
            key = (a.get('property') or a.get('name') or '').lower()
            if key and a.get('content'):
                self.metas[key] = a['content']
        elif tag == 'img' or tag == 'source':
            a['_hint'] = hint + ' ' + ' '.join(self._ctx[-4:])
            self.images.append(a)
        elif tag == 'script' and a.get('type', '').lower() == 'application/ld+json':
            self._in_jsonld, self._jsonld_buf = True, []
        if tag not in ('img', 'link', 'meta', 'source', 'br', 'input', 'hr'):
            self._ctx.append(hint)

    def handle_startendtag(self, tag, attrs):
        if self._svg_depth:
            self._svg_buf.append(self.get_starttag_text() or '')
            return
        self.handle_starttag(tag, attrs)
        if tag not in ('img', 'link', 'meta', 'source', 'br', 'input', 'hr') and self._ctx:
            self._ctx.pop()

    def handle_endtag(self, tag):
        if self._svg_depth:
            self._svg_buf.append(f'</{tag}>')
            self._svg_depth -= 1
            if self._svg_depth == 0:
                self.inline_svgs.append(''.join(self._svg_buf))
            return
        if tag == 'script' and self._in_jsonld:
            self.jsonld.append(''.join(self._jsonld_buf))
            self._in_jsonld = False
        if self._ctx:
            self._ctx.pop()

    def handle_data(self, data):
        if self._svg_depth:
            self._svg_buf.append(data.replace('&', '&amp;').replace('<', '&lt;'))
        elif self._in_jsonld:
            self._jsonld_buf.append(data)


def _first_src(srcset: str) -> list[str]:
    return [part.strip().split(' ')[0] for part in srcset.split(',') if part.strip()]


def _org_logos(node) -> list[str]:
    found = []
    if isinstance(node, list):
        for item in node:
            found += _org_logos(item)
    elif isinstance(node, dict):
        logo = node.get('logo')
        if isinstance(logo, str):
            found.append(logo)
        elif isinstance(logo, dict) and isinstance(logo.get('url'), str):
            found.append(logo['url'])
        for value in node.values():
            if isinstance(value, (list, dict)):
                found += _org_logos(value)
    return found


def is_bot_challenge(body: bytes) -> bool:
    """A tiny page whose only job is to set a cookie by script and reload: an anti-bot challenge, not the site."""
    if len(body) > 20000:
        return False
    text = body.decode('utf-8', 'replace').lower()
    sets_cookie = 'document.cookie' in text
    redirects = 'location.href' in text or 'location.replace' in text or 'location.reload' in text
    has_content = '<img' in text or '<link' in text or '<header' in text or '<nav' in text
    return sets_cookie and redirects and not has_content


class WebsiteProvider(Provider):
    id = 'website'
    name = 'Brand website / original storefront'
    kind = 'site'
    terms = "The brand's own published assets; still trademarks of the owner."
    vector_capable = True

    def availability(self, ctx, env):
        if ctx is not None and not (ctx.storefront_url or ctx.domain):
            return 'skipped', 'no URL or domain to scan'
        return 'ok', None

    def discover(self, ctx: DiscoveryContext, fetcher, env) -> ProviderResult:
        urls = [u for u in [ctx.storefront_url, f'https://{ctx.domain}/' if ctx.domain else None] if u]
        urls = list(dict.fromkeys(urls))
        cands, errors, blocked = [], [], []
        for page_url in urls:
            try:
                resp = fetcher.get(page_url, {'Accept': 'text/html,application/xhtml+xml'})
            except FetchError as err:
                errors.append(str(err))
                continue
            if resp.status != 200:
                errors.append(f'{page_url}: HTTP {resp.status}')
                continue
            if is_bot_challenge(resp.body):
                blocked.append(page_url)
                continue
            cands += self._from_page(resp.url, resp.body.decode('utf-8', 'replace'), ctx, fetcher)
            cands.append(self._cand(urllib.parse.urljoin(resp.url, '/favicon.ico'), resp.url, 'favicon', ctx))
        seen, unique = set(), []
        for cand in cands:
            key = cand['provenance']['sourceUrl'] or cand.get('inlineData', '')[:200]
            if key not in seen:
                seen.add(key)
                unique.append(cand)
        if blocked:
            errors.append('bot protection (JavaScript challenge) at ' + ', '.join(blocked)
                          + ': not bypassed; open the page in a browser and `register` its logo and icon URLs')
        if not unique and blocked:
            return ProviderResult(self.id, 'blocked', message='; '.join(errors))
        if not unique and errors:
            return ProviderResult(self.id, 'error', message='; '.join(errors))
        return ProviderResult(self.id, 'ok' if unique else 'empty', unique, message='; '.join(errors) or None)

    def _cand(self, url: str, page: str, asset_type: str, ctx: DiscoveryContext, **extra) -> dict:
        host = (urllib.parse.urlsplit(url).hostname or '').lower()
        official = any(host == h or host.endswith('.' + h) for h in ctx.official_hosts)
        return store.new_candidate(
            provider_id=self.id, source_url=url, asset_type=asset_type, discoveryPageUrl=page,
            officialStatus='verified' if official else 'unverified',
            sourceReliability='official-website' if official else 'website-referenced-cdn', **extra)

    def _from_page(self, page_url: str, html: str, ctx: DiscoveryContext, fetcher) -> list:
        page = _Page()
        try:
            page.feed(html)
        except Exception:  # malformed markup: keep what was parsed
            pass
        join = lambda u: urllib.parse.urljoin(page_url, u.strip())  # noqa: E731
        out = []
        for rel, a in page.links:
            href = a.get('href')
            if not href:
                continue
            if 'icon' in rel:
                kind = 'favicon' if 'apple-touch' not in rel and 'mask' not in rel else 'icon'
                c = self._cand(join(href), page_url, kind, ctx)
                if a.get('sizes', '').lower() not in ('', 'any'):
                    c['notes'].append(f'declared sizes {a["sizes"]} (verified after download)')
                out.append(c)
            elif rel == 'manifest':
                out += self._manifest(join(href), page_url, ctx, fetcher)
        for img in page.images:
            if not LOGO_HINT.search(img['_hint'] + ' ' + img.get('src', '')):
                continue
            for src in [img.get('src', ''), img.get('data-src', ''), *_first_src(img.get('srcset', ''))]:
                if src and not src.startswith('data:'):
                    out.append(self._cand(join(src), page_url, 'logo', ctx))
        for i, svg in enumerate(page.inline_svgs):
            c = self._cand(f'{page_url}#inline-svg-{i + 1}', page_url, 'logo', ctx)
            if 'xmlns=' not in svg[:300]:
                svg = svg.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"', 1)
            c['inlineData'] = svg
            c['notes'].append('inline SVG from the page header markup')
            out.append(c)
        for key in ('og:image', 'twitter:image'):
            if page.metas.get(key):
                c = self._cand(join(page.metas[key]), page_url, 'social-avatar', ctx)
                c['notes'].append(f'{key}: often a share banner, not a logo')
                out.append(c)
        for block in page.jsonld:
            try:
                for logo in _org_logos(json.loads(block)):
                    out.append(self._cand(join(logo), page_url, 'logo', ctx))
            except (json.JSONDecodeError, TypeError):
                continue
        return out

    def _manifest(self, url: str, page: str, ctx, fetcher) -> list:
        try:
            resp = fetcher.get(url)
            data = json.loads(resp.body.decode('utf-8', 'replace')) if resp.status == 200 else {}
        except (FetchError, json.JSONDecodeError):
            return []
        out = []
        for icon in data.get('icons', []) if isinstance(data, dict) else []:
            if isinstance(icon, dict) and isinstance(icon.get('src'), str):
                out.append(self._cand(urllib.parse.urljoin(url, icon['src']), page, 'icon', ctx))
        return out

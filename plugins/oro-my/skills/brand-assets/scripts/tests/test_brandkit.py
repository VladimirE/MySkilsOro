"""Offline tests: `python3 -m unittest discover -s <skill>/scripts/tests`."""
from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw  # noqa: E402

from brandkit import cli, config, imaging, pipeline, processing, providers, store, svgtools  # noqa: E402

CFG = config.DEFAULTS
T = CFG['thresholds']
VECTOR_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect x="10" y="10" width="80" height="80" fill="#c00"/><circle cx="150" cy="50" r="40" fill="#036"/></svg>'
SQUARE_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="45" fill="#036"/><rect x="30" y="30" width="40" height="40" fill="#fc0"/></svg>'


def png(size=(400, 200), detail=True, color=(200, 0, 0)) -> bytes:
    img = Image.new('RGBA', size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([size[0] // 10, size[1] // 10, size[0] // 2, size[1] - size[1] // 10], fill=color + (255,))
    if detail:
        for x in range(0, size[0], 3):
            d.line([(x, 0), (x, size[1] // 12)], fill=(0, 0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, 'PNG')
    return buf.getvalue()


class SniffTest(unittest.TestCase):
    def test_signature_wins_over_extension(self):
        self.assertEqual(imaging.sniff(png()), 'png')
        self.assertEqual(imaging.sniff(VECTOR_SVG), 'svg')
        self.assertIsNone(imaging.sniff(b'<!doctype html><html><body>404</body></html>'))
        self.assertEqual(imaging.sniff(b'%PDF-1.7\n'), 'pdf')
        self.assertEqual(imaging.sniff(b'\x00\x00\x01\x00rest'), 'ico')


class SvgTest(unittest.TestCase):
    def test_entities_refused(self):
        bomb = b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]><svg xmlns="http://www.w3.org/2000/svg">&a;</svg>'
        with self.assertRaises(svgtools.SvgError):
            svgtools.inspect(bomb)

    def test_sanitize_strips_active_content_and_keeps_geometry(self):
        dirty = (b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10" onload="x()">'
                 b'<script>alert(1)</script><a xlink:href="javascript:alert(1)"><path d="M0 0h10v10z"/></a>'
                 b'<use href="https://evil.example/x.svg#a"/><foreignObject/></svg>')
        before = svgtools.inspect(dirty)
        self.assertTrue(before['unsafe'])
        after = svgtools.inspect(svgtools.sanitize(dirty))
        self.assertEqual(after['unsafe'], [])
        self.assertEqual(after['externalReferences'], [])
        self.assertEqual(after['geometryElements'], 1)
        self.assertTrue(after['hasExplicitSize'])

    def test_wrong_namespace_refused(self):
        with self.assertRaises(svgtools.SvgError):
            svgtools.inspect(b'<svg xmlns="http://w3.org" viewBox="0 0 10 10"><path d="M0 0h10v10z"/></svg>')

    def test_raster_wrapped_svg_is_not_a_vector(self):
        wrapped = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><image href="data:image/png;base64,AAAA" width="10" height="10"/></svg>'
        info = svgtools.inspect(wrapped)
        self.assertTrue(info['isRasterWrapped'])
        self.assertFalse(info['isGenuineVector'])


class FactsTest(unittest.TestCase):
    def test_blank_image_is_flagged(self):
        for img in (Image.new('RGBA', (200, 100), (0, 0, 0, 0)), Image.new('RGB', (200, 100), (240, 240, 240))):
            buf = io.BytesIO()
            img.save(buf, 'PNG')
            self.assertTrue(imaging.analyze_bytes(buf.getvalue(), T)['isBlank'])

    def test_white_mark_on_transparent_is_not_blank(self):
        self.assertFalse(imaging.analyze_bytes(png(color=(255, 255, 255), detail=False), T)['isBlank'])

    def test_upscaled_raster_detected_and_native_not(self):
        small = Image.open(io.BytesIO(png((100, 50))))
        buf = io.BytesIO()
        small.resize((800, 400), Image.BICUBIC).save(buf, 'PNG')
        self.assertTrue(imaging.analyze_bytes(buf.getvalue(), T)['isUpscaled'])
        self.assertFalse(imaging.analyze_bytes(png((800, 400)), T)['isUpscaled'])

    def test_unknown_stays_none(self):
        facts = imaging.analyze_bytes(b'not an image', T)
        self.assertIsNone(facts['width'])
        self.assertIsNone(facts['transparency'])


class RankingTest(unittest.TestCase):
    def _cand(self, provider, official, fmt, vector, width, **extra):
        c = store.new_candidate(provider_id=provider, source_url=f'https://x/{provider}/{width}.{fmt}', asset_type='logo',
                                officialStatus=official, priority=CFG['providers'].get(provider, {}).get('priority', 0))
        c.update(status='candidate', format=fmt, classification='vector' if vector else 'raster', isGenuineVector=vector,
                 width=width, height=width // 2, aspectRatio=2.0, sha256=f'{provider}{width}', dhash=f'{width:016x}', **extra)
        c['provenance']['isUpscaled'] = False
        return c

    def test_official_vector_beats_big_raster_and_third_party_vector(self):
        big_png = self._cand('brandfetch', 'unverified', 'png', False, 2048)
        repo_svg = self._cand('seeklogo', 'third-party', 'svg', True, 300)
        site_svg = self._cand('website', 'verified', 'svg', True, 200)
        cands = [big_png, repo_svg, site_svg]
        store.rank(cands, T)
        self.assertEqual(site_svg['rank'], 1)
        self.assertEqual(repo_svg['tier'], 3)
        self.assertEqual(repo_svg['status'], 'needs-review')

    def test_upscaled_raster_is_not_high_resolution(self):
        c = self._cand('website', 'verified', 'png', False, 800)
        c['provenance']['isUpscaled'] = True
        self.assertEqual(store.tier(c, T), 7)

    def test_duplicate_of_a_logo_takes_the_logo_role(self):
        og = self._cand('website', 'verified', 'png', False, 248)
        og['assetType'] = 'social-avatar'
        shop = self._cand('manual', 'verified', 'png', False, 151)
        shop['dhash'] = og['dhash']
        cands = [og, shop]
        store.deduplicate(cands, T)
        store.rank(cands, T)
        self.assertEqual(shop['duplicateOf'], og['id'])
        self.assertEqual((og['assetType'], og['rankGroup'], og['rank']), ('logo', 'logo', 1))

    def test_reference_only_is_never_ranked(self):
        c = self._cand('logo-dev', 'unverified', 'png', False, 800)
        c['provenance']['downloadPolicy'] = 'reference-only'
        store.rank([c], T)
        self.assertIsNone(c['rank'])

    def test_logo_symbol_favicon_ranked_separately(self):
        logo = self._cand('website', 'verified', 'png', False, 600)
        fav = self._cand('website', 'verified', 'png', False, 32)
        fav['assetType'] = 'favicon'
        store.rank([logo, fav], T)
        self.assertEqual((logo['rank'], fav['rank']), (1, 1))


class JudgeTest(unittest.TestCase):
    def test_non_200_and_tiny_default_are_placeholders(self):
        c = store.new_candidate(provider_id='google-favicon', source_url='u', asset_type='favicon', httpStatus=404)
        store.judge(c, imaging.analyze_bytes(png((16, 16)), T), T)
        self.assertTrue(c['provenance']['isPlaceholder'])
        self.assertEqual(c['status'], 'rejected')
        c2 = store.new_candidate(provider_id='google-favicon', source_url='u', asset_type='favicon', httpStatus=200, requestedWidth=256)
        store.judge(c2, imaging.analyze_bytes(png((16, 16)), T), T)
        self.assertTrue(c2['provenance']['isPlaceholder'])

    def test_html_error_page_rejected(self):
        c = store.new_candidate(provider_id='website', source_url='u')
        store.judge(c, imaging.analyze_bytes(b'<html>not found</html>', T), T)
        self.assertEqual(c['status'], 'rejected')


class ProcessingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_horizontal_logo_refused_for_favicon(self):
        src = self.tmp / 'logo.svg'
        src.write_bytes(VECTOR_SVG)
        with self.assertRaises(processing.ProcessingError):
            processing.favicon(src, self.tmp / 'fav', T, pad=False, allow_upscale=False, name='X', theme_color=None)

    def test_vector_favicon_set_complete_and_valid(self):
        src = self.tmp / 'mark.svg'
        src.write_bytes(SQUARE_SVG)
        res = processing.favicon(src, self.tmp / 'fav', T, pad=False, allow_upscale=False, name='X', theme_color='#003366')
        self.assertEqual(res['skipped'], [])
        results = cli.validate_target(self.tmp / 'fav', CFG)
        self.assertTrue(all(r['passed'] for r in results), [r for r in results if not r['passed']])
        self.assertEqual(Image.open(self.tmp / 'fav' / 'apple-touch-icon.png').size, (180, 180))
        manifest = json.loads((self.tmp / 'fav' / 'site.webmanifest').read_text())
        self.assertEqual(len(manifest['icons']), 2)

    def test_square_icon_with_wide_mark_is_accepted(self):
        src = self.tmp / 'icon.png'
        src.write_bytes(png((256, 256)))
        res = processing.favicon(src, self.tmp / 'fav', T, pad=False, allow_upscale=False, name='X', theme_color=None)
        self.assertIn('favicon-32x32.png', [o['file'] for o in res['outputs']])

    def test_symbol_keeps_the_whole_stacked_mark(self):
        # A mark with its own small gap (dome + brim) above a wordmark; the cut is at the widest gap.
        logo = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">'
                b'<rect x="150" y="0" width="100" height="80" fill="#c00"/>'
                b'<rect x="130" y="88" width="140" height="12" fill="#c00"/>'
                b'<rect x="0" y="200" width="400" height="60" fill="#333"/></svg>')
        src = self.tmp / 'logo.svg'
        src.write_bytes(logo)
        res = processing.symbol(src, self.tmp / 'symbol.svg')
        self.assertEqual((res['geometryKept'], res['geometryRemoved']), (2, 1))
        info = svgtools.inspect((self.tmp / 'symbol.svg').read_bytes())
        self.assertTrue(info['isGenuineVector'])
        self.assertEqual(info['width'], info['height'])

    def test_symbol_of_a_stacked_wordmark_is_its_first_line(self):
        # VPG / force / sensors: the gap after VPG (40) is a little narrower than the one before sensors (50).
        logo = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400">'
                b'<rect x="0" y="0" width="200" height="60" fill="#09d"/>'
                b'<rect x="0" y="100" width="300" height="100" fill="#222"/>'
                b'<rect x="0" y="250" width="400" height="100" fill="#222"/></svg>')
        src = self.tmp / 'logo.svg'
        src.write_bytes(logo)
        res = processing.symbol(src, self.tmp / 'symbol.svg')
        self.assertEqual((res['pick'], res['geometryKept']), ('top', 1))

    def test_symbol_found_with_a_tight_gap_beside_the_wordmark(self):
        # Mark 0-100, a 6px gap (1.5%), then two text lines whose letters leave narrow gaps of their own.
        logo = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 100">'
                b'<rect x="0" y="0" width="100" height="100" fill="#234"/>'
                b'<rect x="106" y="10" width="60" height="35" fill="#234"/><rect x="170" y="10" width="60" height="35" fill="#234"/>'
                b'<rect x="106" y="55" width="62" height="35" fill="#234"/><rect x="172" y="55" width="60" height="35" fill="#234"/></svg>')
        src = self.tmp / 'logo.svg'
        src.write_bytes(logo)
        res = processing.symbol(src, self.tmp / 'symbol.svg')
        self.assertEqual((res['pick'], res['geometryKept']), ('left', 1))

    def test_logo_small_is_a_44px_square(self):
        src = self.tmp / 'mark.svg'
        src.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 100"><rect width="80" height="100" fill="#234"/></svg>')
        res = processing.sized_svg(src, self.tmp / 'logo-small.svg', 44, square=True)
        info = svgtools.inspect((self.tmp / 'logo-small.svg').read_bytes())
        self.assertEqual((info['width'], info['height']), (44.0, 44.0))
        self.assertTrue(info['isGenuineVector'])
        self.assertEqual(res['viewBox'], '-10 0 100 100')

    def test_logo_height_keeps_proportions(self):
        src = self.tmp / 'logo.svg'
        src.write_bytes(VECTOR_SVG)
        res = processing.sized_svg(src, self.tmp / 'out.svg', 50)
        self.assertEqual((res['width'], res['height']), (100.0, 50))

    def test_theme_snippet_wires_all_three_logo_keys_and_oro_favicons(self):
        opt, fav = self.tmp / 'optimized', self.tmp / 'favicon'
        opt.mkdir()
        (opt / 'logo.svg').write_bytes(VECTOR_SVG)
        (self.tmp / 'mark.svg').write_bytes(SQUARE_SVG)
        processing.sized_svg(self.tmp / 'mark.svg', opt / 'logo-small.svg', 44, square=True)
        processing.favicon(self.tmp / 'mark.svg', fav, T, pad=False, allow_upscale=False, name='X', theme_color=None)
        snippet = processing.theme_snippet(opt, fav, 'bundles/app/acme/images')
        self.assertIn("logo: 'bundles/app/acme/images/logo.svg'", snippet)
        self.assertIn("logo_small: 'bundles/app/acme/images/logo-small.svg'", snippet)
        self.assertIn("logo_high_res: 'bundles/app/acme/images/logo.svg'", snippet)
        self.assertIn("favicons_path: 'bundles/app/acme/images/favicons/'", snippet)
        for name in ('favicon.svg', 'favicon.ico', 'favicon-96x96.png', 'apple-touch-icon.png', 'site.webmanifest',
                     'web-app-manifest-192x192.png', 'web-app-manifest-512x512.png'):
            self.assertTrue((fav / name).exists(), name)
        manifest = json.loads((fav / 'site.webmanifest').read_text())
        self.assertEqual([i['src'] for i in manifest['icons']], ['web-app-manifest-192x192.png', 'web-app-manifest-512x512.png'])

    def test_white_wordmark_on_transparent_keeps_its_white_ink(self):
        img = Image.new('RGBA', (400, 100), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rectangle([10, 10, 150, 90], fill=(255, 255, 255, 255))
        d.rectangle([200, 10, 390, 90], fill=(0, 158, 219, 255))
        self.assertEqual(processing._paper_for(img), (0, 0, 0))
        _, palette = processing._prepare_for_trace(img, None, 800)
        self.assertIn('#ffffff', palette)
        self.assertIn('#009edb', palette)

    def test_header_fit_flags_text_size_and_contrast(self):
        acme = (b'<svg xmlns="http://www.w3.org/2000/svg" width="168" height="40" viewBox="0 0 168 40">'
                b'<rect width="36" height="36" fill="#f2a541"/><text x="48" y="28" fill="#ffffff">Acme</text></svg>')
        src = self.tmp / 'acme.svg'
        src.write_bytes(acme)
        res = processing.header_fit(src, 44, 14, '#2a1740')
        self.assertEqual(res['logoWidth'], 199)
        self.assertTrue(any('own height' in i for i in res['issues']))
        self.assertTrue(any('<text>' in i for i in res['issues']))
        dark = self.tmp / 'dark.svg'
        dark.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" width="58" height="44" viewBox="0 0 58 44">'
                         b'<path d="M0 0h58v44z" fill="#242021"/></svg>')
        res = processing.header_fit(dark, 44, 14, '#002434')
        self.assertTrue(any('under 3:1' in i for i in res['issues']))
        self.assertEqual(processing.short_name('VPG Force Sensors'), 'VPG Force')

    def test_small_raster_not_upscaled(self):
        src = self.tmp / 'small.png'
        src.write_bytes(png((300, 150)))
        res = processing.optimize(src, self.tmp / 'opt', [256, 512], False, False)
        self.assertEqual([s['width'] for s in res['skipped']], [512])
        self.assertFalse((self.tmp / 'opt' / 'logo-512.png').exists())

    def test_original_file_untouched(self):
        src = self.tmp / 'logo.svg'
        src.write_bytes(VECTOR_SVG)
        project = store.Project.open(str(self.tmp / 'out'), 'p')
        pipeline.add_local(src, project, 'logo', 'verified')
        processing.optimize(src, project.root / 'optimized', [256], True, False)
        self.assertEqual(src.read_bytes(), VECTOR_SVG)
        self.assertEqual((project.root / 'original' / 'logo.svg').read_bytes(), VECTOR_SVG)


class ProviderTest(unittest.TestCase):
    def test_missing_credentials_and_deprecated_do_not_run(self):
        ctx = providers.DiscoveryContext(domain='example.com')
        bf = providers.by_id('brandfetch')
        self.assertEqual(bf.availability(ctx, {'BRANDFETCH_API_KEY': None})[0], 'missing-credentials')
        chosen, skipped = providers.select(CFG, None, False, False)
        self.assertNotIn('clearbit', [p.id for p in chosen])
        self.assertIn('clearbit', [r.provider_id for r in skipped])

    def test_failing_provider_does_not_stop_others(self):
        class Boom(providers.Provider):
            id = 'boom'

            def discover(self, ctx, fetcher, env):
                raise RuntimeError('down')

        class Fine(providers.Provider):
            id = 'fine'

            def discover(self, ctx, fetcher, env):
                return providers.ProviderResult('fine', 'empty')

        res = providers.run([Boom(), Fine()], providers.DiscoveryContext(domain='example.com'), None, CFG)
        self.assertEqual([r.status for r in res], ['error', 'empty'])

    def test_website_parser_finds_logo_icons_and_inline_svg(self):
        from brandkit.providers.website import WebsiteProvider
        html = ('<html><head><link rel="icon" href="/fav.png" sizes="32x32"><link rel="apple-touch-icon" href="/a.png">'
                '<script type="application/ld+json">{"@type":"Organization","logo":"https://cdn.other.net/l.svg"}</script></head>'
                '<body><header class="site-header"><a class="logo"><svg viewBox="0 0 10 10"><path d="M0 0h10v10z"/></svg></a>'
                '<img class="header-logo" src="/img/logo.png"><img src="/hero.jpg"></header></body></html>')
        ctx = providers.DiscoveryContext(domain='example.com')
        found = WebsiteProvider()._from_page('https://www.example.com/', html, ctx, None)
        urls = {c['provenance']['sourceUrl']: c for c in found}
        self.assertIn('https://www.example.com/fav.png', urls)
        self.assertIn('https://www.example.com/img/logo.png', urls)
        self.assertNotIn('https://www.example.com/hero.jpg', urls)
        self.assertEqual(urls['https://www.example.com/img/logo.png']['provenance']['officialStatus'], 'verified')
        self.assertEqual(urls['https://cdn.other.net/l.svg']['provenance']['officialStatus'], 'unverified')
        inline = [c for c in found if c.get('inlineData')]
        self.assertEqual(len(inline), 1)
        self.assertTrue(svgtools.inspect(inline[0]['inlineData'].encode())['isGenuineVector'])


class ChallengeTest(unittest.TestCase):
    def test_js_cookie_challenge_detected_and_real_page_not(self):
        from brandkit.providers.website import is_bot_challenge
        challenge = (b'<html><body><script src="/aes.min.js"></script><script>document.cookie="X=1";'
                     b'document.location.href="https://shop.example.com/?x=1";</script></body></html>')
        self.assertTrue(is_bot_challenge(challenge))
        self.assertFalse(is_bot_challenge(b'<html><head><link rel="icon" href="/f.ico"></head><body><img src="/logo.png">'
                                          b'<script>document.cookie="a=1";location.href="/"</script></body></html>'))

    def test_stock_oro_favicon_is_a_placeholder(self):
        c = store.new_candidate(provider_id='website', source_url='u', asset_type='favicon', httpStatus=200)
        facts = {'format': 'png', 'problems': [], 'dhash': '3170e2c69eb8f071', 'isBlank': False, 'classification': 'raster', 'width': 16}
        store.judge(c, facts, T)
        self.assertTrue(c['provenance']['isPlaceholder'])
        self.assertEqual(c['status'], 'rejected')


class NetTest(unittest.TestCase):
    def test_private_and_non_http_refused(self):
        from brandkit.net import Fetcher, FetchError
        f = Fetcher(5, 1000, 0, 'test')
        for url in ('file:///etc/passwd', 'http://127.0.0.1/', 'http://user:pw@example.com/'):
            with self.assertRaises(FetchError):
                f.get(url)


if __name__ == '__main__':
    unittest.main()

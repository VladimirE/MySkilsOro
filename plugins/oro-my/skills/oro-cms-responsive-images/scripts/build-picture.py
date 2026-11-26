"""Prints a responsive <picture> for OroCommerce WYSIWYG content: WebP @1x/@2x per tier, a 1x-only fallback.

Run with `python3 -I`. Nothing is written; paste the output into the content (or let a fixture script use it).
"""
import argparse
import html


def call(asset: str, uuid: str, flt: str, fmt: str) -> str:
    return "{{ wysiwyg_image('%s','%s','%s','%s') }}" % (asset, uuid, flt, fmt)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--asset', required=True, help="digital asset id, or %%asset:<file name>|<bytes>%% placeholder")
    ap.add_argument('--uuid', required=True, help='the uuid this usage already has')
    ap.add_argument('--tier', action='append', required=True,
                    help='"<media query>=<1x filter>,<2x filter>", narrowest first; "default=..." last')
    ap.add_argument('--fallback', action='append', default=[],
                    help='media query of a tier that also gets a 1x PNG/JPEG source (default tier is the <img>)')
    ap.add_argument('--fallback-format', default='', help="'' keeps the source format (png/jpg)")
    ap.add_argument('--width', type=int, required=True, help='intrinsic width of the source file')
    ap.add_argument('--height', type=int, required=True, help='intrinsic height of the source file')
    ap.add_argument('--alt', required=True)
    ap.add_argument('--lazy', action='store_true', help='below the fold')
    ap.add_argument('--hero', action='store_true', help='first visible picture: fetchpriority="high"')
    ap.add_argument('--picture-id')
    ap.add_argument('--img-id')
    a = ap.parse_args()

    tiers = []
    for t in a.tier:
        media, filters = t.rsplit('=', 1)
        x1, x2 = (f.strip() for f in filters.split(','))
        tiers.append((None if media.strip() == 'default' else media.strip(), x1, x2))
    if tiers[-1][0] is not None:
        raise SystemExit('the last --tier must be "default=..."')
    by_media = {m: x1 for m, x1, _ in tiers}

    out = ['<picture%s>' % (f' id="{a.picture_id}"' if a.picture_id else '')]
    for media, x1, x2 in tiers:
        mq = f' media="{media}"' if media else ''
        out.append(f'<source{mq} srcset="{call(a.asset, a.uuid, x1, "webp")} 1x, '
                   f'{call(a.asset, a.uuid, x2, "webp")} 2x" type="image/webp"/>')
    for media in a.fallback:
        if media not in by_media:
            raise SystemExit(f'--fallback {media!r} names no tier')
        out.append(f'<source media="{media}" srcset="{call(a.asset, a.uuid, by_media[media], a.fallback_format)}"/>')
    attrs = [f'src="{call(a.asset, a.uuid, tiers[-1][1], a.fallback_format)}"', f'alt="{html.escape(a.alt)}"']
    if a.img_id:
        attrs.append(f'id="{a.img_id}"')
    if a.lazy:
        attrs.append('loading="lazy"')
    if a.hero:
        attrs.append('fetchpriority="high"')
    attrs += [f'width="{a.width}"', f'height="{a.height}"']
    out.append('<img ' + ' '.join(attrs) + '/>')
    out.append('</picture>')
    print(''.join(out))


if __name__ == '__main__':
    main()

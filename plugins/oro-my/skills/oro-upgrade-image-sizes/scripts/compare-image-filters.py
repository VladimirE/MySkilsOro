"""Compares the image filter URLs of a site before and after an OroCommerce upgrade and prints the decision table
plus the server commands that pre-warm only the product image sizes that changed.

Run with `python3 -I`. Input: two .jsonl files written by collect-image-urls.sh, one line per page, with the same
page labels on both sides. Nothing is written; the Markdown goes to stdout.

A filter is stored under /media/cache/attachment/filter/<filter>/<md5 of its config>/<file id>/<file>. The same
hash on both sides means the upgraded site reads the files that are already stored; a different hash means a new
URL with nothing stored yet.
"""
import argparse
import json
import sys


def load(path: str) -> dict:
    pages = {}
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            pages[row['label']] = row
    return pages


def size(value) -> str:
    if not value:
        return '—'
    if value == 'error':
        return 'not loaded'
    return '%s×%s' % (value[0], value[1])


def side(entries: list) -> str:
    if not entries:
        return 'not used'
    best = max(entries, key=lambda e: (e.get('shown') or [0])[0])
    shown = best.get('shown')
    text = size(best.get('file'))
    return '%s → %s' % (text, size(shown)) if shown else '%s (not shown at this width)' % text


def verdict(before: list, after: list) -> tuple:
    if not after:
        return 'not used after', None
    if not before:
        return 'new filter', True
    b = {e['ext']: set(e['hashes']) for e in before}
    a = {e['ext']: set(e['hashes']) for e in after}
    notes, changed = [], False
    for ext in sorted(a):
        if ext not in b:
            notes.append('%s new' % ext)
            changed = True
        elif a[ext] == b[ext]:
            notes.append('%s same' % ext)
        else:
            notes.append('%s different' % ext)
            changed = True
    multi = [ext for ext, h in a.items() if len(h) > 1]
    if multi:
        notes.append('several hashes on one page: %s' % ', '.join(multi))
    return ', '.join(notes), changed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--before', required=True, help='.jsonl collected on the current production site')
    ap.add_argument('--after', required=True, help='.jsonl collected on the upgraded site (local or staging)')
    ap.add_argument('--before-name', default='Before')
    ap.add_argument('--after-name', default='After')
    ap.add_argument('--product-filter', action='append', default=[],
                    help='filters product:image:resize-all builds (default: every filter named product_*)')
    ap.add_argument('--website-id', action='append', default=[],
                    help='one resize-all line per website (EE --website-id); omit for one run over all websites')
    ap.add_argument('--console', default='bin/console',
                    help="console prefix for the commands, e.g. 'orocloud-cli app:console' quoted per call")
    a = ap.parse_args()

    before, after = load(a.before), load(a.after)
    labels = [l for l in after if l in before] + [l for l in after if l not in before]
    missing = [l for l in before if l not in after]

    def is_product(name: str) -> bool:
        return name in a.product_filter if a.product_filter else name.startswith('product_')

    print('| Page | Filter | %s: file → shown | %s: file → shown | Hash | Regenerate? |' % (a.before_name, a.after_name))
    print('| --- | --- | --- | --- | --- | --- |')
    to_warm, on_demand = set(), set()
    for label in labels:
        b_entries = before.get(label, {}).get('entries', [])
        a_entries = after[label]['entries']
        filters = sorted({e['filter'] for e in a_entries} | {e['filter'] for e in b_entries})
        for flt in filters:
            b = [e for e in b_entries if e['filter'] == flt]
            f = [e for e in a_entries if e['filter'] == flt]
            note, changed = verdict(b, f)
            if changed is None:
                answer = 'n/a'
            elif not changed:
                answer = 'No'
            elif is_product(flt):
                answer = '**Yes**'
                to_warm.add(flt)
            else:
                answer = '**Yes**, on first request'
                on_demand.add(flt)
            print('| %s | **%s** | %s | %s | %s | %s |' % (label, flt, side(b), side(f), note, answer))

    unchanged = sorted({e['filter'] for p in after.values() for e in p['entries']} - to_warm - on_demand)
    print()
    print('Unchanged filters (stored files reused): %s' % (', '.join(unchanged) or 'none'))
    if missing:
        print('Pages only collected on the %s side: %s' % (a.before_name, ', '.join(missing)))
    print()
    if to_warm:
        dims = ' \\\n  '.join('--dimension=%s' % d for d in sorted(to_warm))
        print('Pre-warm only the product sizes that changed (no `--force`):')
        print()
        print('```bash')
        for website in a.website_id or [None]:
            suffix = ' \\\n  --website-id=%s' % website if website else ''
            print('%s product:image:resize-all \\\n  %s%s' % (a.console, dims, suffix))
        print('```')
    else:
        print('No product size changed: no resize-all run is needed.')
    if on_demand:
        print()
        print('Changed, but no bulk command exists; Oro renders them on the first request: %s'
              % ', '.join(sorted(on_demand)))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        sys.exit('compare-image-filters: %s' % exc)

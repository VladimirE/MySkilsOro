#!/usr/bin/env bash
# Prints the rendered size of every image matching a selector at a ladder of viewport widths.
# Usage: measure-slots.sh <playwright-cli session> <url> '<css selector>' [widths...]
set -euo pipefail

session="$1"
url="$2"
selector="$3"
shift 3
widths=("$@")
if [ ${#widths[@]} -eq 0 ]; then
    widths=(2560 1920 1600 1440 1280 1100 1099 992 991 900 768 767 700 699 600 481 480 414 390 360 320)
fi

playwright-cli -s="$session" open about:blank >/dev/null 2>&1 || true
playwright-cli -s="$session" goto "$url" >/dev/null 2>&1

# The selector travels as JSON so quotes in it cannot break the evaluated function.
sel_json=$(printf '%s' "$selector" | python3 -I -c 'import json,sys; print(json.dumps(sys.stdin.read()))')
probe="async () => { const s=${sel_json}; const imgs=[...document.querySelectorAll(s)]; imgs.forEach(i => { i.loading='eager'; }); await Promise.all(imgs.map(i => i.complete && i.naturalWidth ? null : new Promise(r => { i.addEventListener('load', r, {once: true}); i.addEventListener('error', r, {once: true}); setTimeout(r, 4000); }))); return imgs.map(i => { const r=i.getBoundingClientRect(); const pic=i.closest('picture'); const box=(pic && getComputedStyle(pic).display!=='contents') ? pic : (pic||i).parentElement; const cs=getComputedStyle(box); const p={width: box.getBoundingClientRect().width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight)}; return Math.round(r.width)+'x'+Math.round(r.height)+' (parent '+Math.round(p.width)+', file '+i.naturalWidth+'x'+i.naturalHeight+')'; }).join('  '); }"

for w in "${widths[@]}"; do
    playwright-cli -s="$session" resize "$w" 900 >/dev/null 2>&1
    printf '%5s: %s\n' "$w" "$(playwright-cli -s="$session" eval "$probe" 2>&1 | sed -n 2p)"
done

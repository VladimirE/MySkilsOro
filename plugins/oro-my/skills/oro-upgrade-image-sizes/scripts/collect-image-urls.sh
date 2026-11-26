#!/usr/bin/env bash
# Collects every LiipImagine filter URL a storefront page references, with the hash, the stored file size and the
# size it is shown at. Prints one JSON line; append it to a .jsonl file per side (before / after the upgrade).
#
# Usage: collect-image-urls.sh <playwright-cli session> <page label> <url> [viewport width, default 1440]
#
# Read-only for the page: it only GETs the URLs the page itself already references (one per filter and format).
set -euo pipefail

session="$1"
label="$2"
url="$3"
width="${4:-1440}"

playwright-cli -s="$session" open about:blank >/dev/null 2>&1 || true
playwright-cli -s="$session" resize "$width" 900 >/dev/null 2>&1
playwright-cli -s="$session" goto "$url" >/dev/null 2>&1

# Scroll through the page so lazy images resolve their currentSrc, then read the whole DOM: <img>, <source>,
# data-* attributes and JSON component options (gallery popup, zoom) all carry filter URLs.
probe='async () => {
  for (let y = 0; y < document.body.scrollHeight; y += 600) { window.scrollTo(0, y); await new Promise(r => setTimeout(r, 120)); }
  window.scrollTo(0, 0);
  document.querySelectorAll("img[loading=lazy]").forEach(i => { i.loading = "eager"; });
  await new Promise(r => setTimeout(r, 1500));
  const re = /\/media\/cache\/attachment\/(filter|resize)\/([A-Za-z0-9_]+)\/([0-9a-f]{32})\/(\d+)\/([^"\x27\s)?,\\]+)/g;
  const extOf = n => (n.split(".").pop() || "").toLowerCase();
  const html = document.documentElement.outerHTML.replace(/\\\//g, "/").replace(/&amp;/g, "&");
  const seen = {};
  for (const m of html.matchAll(re)) {
    const key = m[2] + "|" + extOf(m[5]);
    if (!seen[key]) { seen[key] = {filter: m[2], ext: extOf(m[5]), kind: m[1], url: m[0], hashes: [], shown: null, file: null, count: 0}; }
    if (!seen[key].hashes.includes(m[3])) { seen[key].hashes.push(m[3]); }
    seen[key].count++;
  }
  for (const img of document.images) {
    const m = (img.currentSrc || img.src || "").match(/\/media\/cache\/attachment\/(?:filter|resize)\/([A-Za-z0-9_]+)\/[0-9a-f]{32}\/\d+\/([^?]+)/);
    const r = img.getBoundingClientRect();
    if (!m || !r.width) { continue; }
    const e = seen[m[1] + "|" + extOf(m[2])];
    if (!e) { continue; }
    // Keep the largest rendering and the file of that same <img>, so "file → shown" describes one picture.
    if (!e.shown || r.width > e.shown[0]) {
      e.shown = [Math.round(r.width), Math.round(r.height)];
      e.file = img.naturalWidth ? [img.naturalWidth, img.naturalHeight] : e.file;
    }
  }
  await Promise.all(Object.values(seen).filter(e => !e.file).map(e => new Promise(res => {
    const i = new Image();
    const t = setTimeout(res, 8000);
    i.onload = () => { e.file = [i.naturalWidth, i.naturalHeight]; clearTimeout(t); res(); };
    i.onerror = () => { e.file = "error"; clearTimeout(t); res(); };
    i.src = e.url;
  })));
  return JSON.stringify({page: location.pathname, entries: Object.values(seen)});
}'

raw=$(playwright-cli -s="$session" eval "$probe" 2>&1)

# playwright-cli prints "### Result" and then the returned string as a JSON literal on the next line.
printf '%s' "$raw" | python3 -I -c '
import json, sys
label, url, width = sys.argv[1], sys.argv[2], int(sys.argv[3])
lines = sys.stdin.read().splitlines()
try:
    payload = json.loads(json.loads(lines[lines.index("### Result") + 1]))
except (ValueError, IndexError) as exc:
    sys.exit("could not read the page result (%s):\n%s" % (exc, "\n".join(lines[:20])))
payload.update({"label": label, "url": url, "viewport": width})
print(json.dumps(payload))
' "$label" "$url" "$width"

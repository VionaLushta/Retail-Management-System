"""Search Wikimedia Commons for a fixed 20-product, read-only pilot."""

import html
import json
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "frontend/src/demo/dataset-products.json"
ENDPOINT = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "RetailManagementImagePilot/1.0 (https://github.com/VionaLushta/Retail-Management-System)"
SKIP = {"a", "and", "the", "of", "for", "with", "set"}
LICENSE = re.compile(r"^https://creativecommons\.org/(?:licenses/by(?:-sa)?/[1-4]\.0|publicdomain/(?:zero|mark)/1\.0)/?$")
UNSUITABLE = re.compile(
    r"\b(?:watermark|logo|illustration|generated|flag of|diagram|vector|street lantern|wall lantern|lighthouse)\b",
    re.I,
)


def tokens(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    return {word for word in re.findall(r"[a-z0-9]+", text) if word not in SKIP}


def search(code, description):
    normalized = " ".join(unicodedata.normalize("NFKC", description).split())
    for query in (f'"{code}" {normalized}', normalized):
        params = urlencode({
            "action": "query", "format": "json", "formatversion": 2,
            "generator": "search", "gsrnamespace": 6, "gsrsearch": query,
            "gsrlimit": 8, "prop": "imageinfo",
            "iiprop": "url|mime|size|extmetadata", "iiurlwidth": 480,
        })
        time.sleep(0.3)
        with urlopen(Request(f"{ENDPOINT}?{params}", headers={"User-Agent": USER_AGENT}), timeout=15) as response:
            result = json.load(response)
        if "error" in result:
            raise ValueError("Commons returned an API error")
        yield from result.get("query", {}).get("pages", [])


def shortlist(code, description, used):
    wanted = tokens(description)
    by_url = {}
    for page in search(code, description):
        info = page.get("imageinfo", [{}])[0]
        meta = info.get("extmetadata", {})
        license_url = meta.get("LicenseUrl", {}).get("value", "")
        source = info.get("descriptionurl", "")
        image = info.get("thumburl", "")
        title = page["title"].removeprefix("File:")
        if (
            not LICENSE.fullmatch(license_url)
            or urlsplit(source).hostname != "commons.wikimedia.org"
            or urlsplit(image).hostname not in {"upload.wikimedia.org", "thumb.wikimedia.org"}
            or info.get("mime") != "image/jpeg"
            or min(info.get("width", 0), info.get("height", 0)) < 350
            or UNSUITABLE.search(title)
            or source in used
        ):
            continue
        words = tokens(title)
        title_overlap = len(wanted & words) / len(wanted)
        categories = tokens(meta.get("Categories", {}).get("value", ""))
        overlap = len(wanted & (words | categories)) / len(wanted)
        if not title_overlap or overlap < 0.50:
            continue
        exact_code = code.casefold() in words
        score = min(0.95, 0.52 * title_overlap + 0.20 * overlap + (0.23 if exact_code else 0))
        author = html.unescape(re.sub(r"<[^>]*>", "", meta.get("Artist", {}).get("value", ""))).strip()
        if not author and "/licenses/" in license_url:
            continue
        by_url[source] = (score, title, image, source, license_url, author)
    return sorted(by_url.values(), reverse=True)


def report():
    rows = json.loads(CATALOG.read_text(encoding="utf-8"))["rows"]
    named = [row for row in rows if row[1] and tokens(row[1])]
    # Ten visible catalog products plus ten spaced throughout the remaining catalog.
    sample = named[:10] + [named[10 + index * (len(named) - 11) // 9] for index in range(10)]
    used = set()
    counts = Counter()
    cards = []
    escape = html.escape
    for code, description, *_ in sample:
        try:
            candidates = shortlist(code, description, used)
            status = "Pending review" if candidates else "Unmatched"
        except (OSError, ValueError, KeyError):
            candidates, status = [], "Failed"
        counts[status] += 1
        print(f"{code}: {status}", flush=True)
        photo = '<div class="empty">No eligible candidate</div>'
        if candidates:
            score, title, image, source, license_url, author = candidates[0]
            used.add(source)
            photo = (
                f'<img src="{escape(image)}" alt="{escape(title)}" loading="lazy">'
                f'<p>{escape(title)}</p><p>Score {score:.2f} · {escape(author)}</p>'
                f'<a href="{escape(source)}">Source</a> · <a href="{escape(license_url)}">License</a>'
            )
        cards.append(f'<article><small>{escape(code)} · {status}</small><h2>{escape(description)}</h2>{photo}</article>')
    summary = " · ".join(f"{name} {counts[name]}" for name in ("Matched", "Pending review", "Unmatched", "Failed"))
    output = ROOT / "docs/product-image-pilot.html"
    output.write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer"><title>Product image pilot</title>'
        '<style>body{margin:2rem auto;padding:0 1rem;max-width:75rem;background:#f5f6f8;color:#182333;font:16px system-ui}'
        'main{display:grid;grid-template-columns:repeat(auto-fit,minmax(245px,1fr));gap:1rem}'
        'article{background:white;padding:1rem;border:1px solid #dce1e8;border-radius:.7rem}'
        'h2{font-size:1rem;min-height:2.8em}small{color:#4d5f74}img,.empty{width:100%;aspect-ratio:4/3;object-fit:contain;background:#eef0f4}'
        '.empty{display:grid;place-items:center}a{color:#174da0}</style>'
        '<h1>Product image pilot</h1>'
        '<p>20 source products searched on Wikimedia Commons. Scores use title and category overlap and stock-code evidence. Photos are candidates awaiting visual review.</p>'
        f'<p><strong>{summary}</strong></p><main>{"".join(cards)}</main></html>',
        encoding="utf-8",
    )
    print(summary)


if __name__ == "__main__":
    report()

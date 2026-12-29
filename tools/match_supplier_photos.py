"""Match an authorized supplier export to the offline Online Retail catalog."""

import argparse
import html
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "frontend/src/demo/dataset-products.json"
NON_MERCHANDISE = {"POST", "D", "C2", "DOT", "M", "BANK CHARGES", "S", "AMAZONFEE"}
RIGHTS = {"CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "supplier-written-permission"}


def normalize(value):
    value = unicodedata.normalize("NFKC", value or "").casefold()
    value = re.sub(r"\bretro\s+spot\b", "retrospot", value)
    return " ".join(re.findall(r"[\w]+", value))


def https(url):
    parts = urlsplit(url or "")
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username


def compare(catalog, feed, recovered):
    by_code = defaultdict(list)
    image_owners = defaultdict(set)
    for record in feed:
        code = record["stock_code"].strip().upper()
        by_code[code].append(record)
        if https(record.get("image_url")):
            image_owners[record["image_url"]].add(code)
    for code, original, *_ in catalog:
        description = original or recovered.get(code)
        candidates = by_code[code.strip().upper()]
        exact = [item for item in candidates if normalize(description)
                 and normalize(item.get("description")) == normalize(description)]
        aliases = [
            item for item in candidates if item not in exact and normalize(description)
            and normalize(item.get("reviewed_catalog_description")) == normalize(description)
            and item.get("identity_evidence")
        ]
        confirmed = exact + aliases
        eligible = [
            item for item in confirmed
            if item.get("license") in RIGHTS and item.get("attribution")
            and https(item.get("rights_url")) and https(item.get("image_url"))
            and https(item.get("source_url")) and len(image_owners[item["image_url"]]) == 1
        ]
        chosen = (eligible or confirmed or candidates or [None])[0]
        if code.upper() in NON_MERCHANDISE or code.casefold().startswith("gift_"):
            status = "Out of merchandise scope"
        elif len({item["image_url"] for item in eligible}) == 1 and len(eligible) == 1:
            status = "Licensed exact candidate"
        elif confirmed:
            status = "Supplier match — rights or image unresolved"
        elif candidates:
            status = "Candidate — identity unverified"
        elif not description:
            status = "Missing description"
        else:
            status = "No supplier evidence"
        yield {
            "stock_code": code, "original": original, "description": description,
            "status": status, "confidence": 1.0 if chosen in exact else 0.95 if chosen in aliases else None,
            "candidate": chosen,
        }


def render(results):
    e = html.escape
    counts = Counter(row["status"] for row in results)
    summary = " · ".join(f"{number} {status.lower()}" for status, number in counts.items())
    cards = []
    for row in results:
        item = row["candidate"] or {}
        status = row["status"]
        media = '<div class="empty">No verified reusable photograph</div>'
        if status == "Licensed exact candidate":
            media = f'<img src="{e(item["image_url"])}" alt="{e(row["description"])}" loading="lazy">'
        detail = ""
        if item:
            detail += f'<p>{e(item["description"])}</p>'
            if https(item.get("source_url")):
                detail += f'<p><a href="{e(item["source_url"])}">Original supplier page and photo</a></p>'
            if https(item.get("rights_url")):
                detail += f'<p><a href="{e(item["rights_url"])}">Usage rights</a> · {e(item.get("license") or "No catalog reuse verified")}</p>'
            if item.get("attribution"):
                detail += f'<p>{e(item["attribution"])}</p>'
        if row["confidence"] == 1:
            confidence = "1.00 · exact SKU and normalized title"
        elif row["confidence"] == 0.95:
            confidence = "0.95 · exact SKU and reviewed title equivalence"
            detail += f'<p>{e(item["identity_evidence"])}</p>'
        else:
            confidence = "Unscored"
        cards.append(
            f'<article><small>{e(row["stock_code"])} · {e(status)}</small>'
            f'<h2>{e(row["original"] or "No original description")}</h2>{media}'
            f'<p>{e(confidence)}</p>{detail}</article>'
        )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer"><title>Supplier photo pilot</title>'
        '<style>body{margin:2rem auto;padding:0 1rem;max-width:78rem;background:#f4f6f8;color:#172332;font:16px system-ui}'
        'main{display:grid;grid-template-columns:repeat(auto-fit,minmax(235px,1fr));gap:1rem}'
        'article{background:white;padding:1rem;border:1px solid #d8dfe8;border-radius:.6rem}'
        'h2{font-size:1rem;min-height:2.5em}small{color:#46566a}a{color:#174b98}'
        'img,.empty{width:100%;aspect-ratio:4/3;background:#eff2f5;object-fit:contain}'
        '.empty{display:grid;place-items:center;color:#4e5f73;text-align:center}</style>'
        '<h1>Supplier photo pilot</h1><p>Exact SKU and normalized title are scored independently of photo rights. '
        'Supplier pages are linked where found. Only rights-cleared images may be embedded.</p>'
        f'<p><strong>{e(summary)}</strong></p><main>{"".join(cards)}</main></html>'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed", required=True, type=Path, help="JSON list of supplier product records")
    parser.add_argument("--recoveries", type=Path, help="JSON object of only accepted descriptions by SKU")
    parser.add_argument("--sample", type=Path, help="Optional newline-delimited stock codes")
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))["rows"]
    if args.sample:
        codes = args.sample.read_text(encoding="utf-8").split()
        if len(set(codes)) != len(codes):
            parser.error("sample contains duplicate stock codes")
        index = {row[0]: row for row in catalog}
        catalog = [index[code] for code in codes]
    feed = json.loads(args.feed.read_text(encoding="utf-8"))
    recovered = json.loads(args.recoveries.read_text(encoding="utf-8"))["accepted"] if args.recoveries else {}
    results = list(compare(catalog, feed, recovered))
    args.report.write_text(render(results), encoding="utf-8")
    print(dict(Counter(row["status"] for row in results)))


if __name__ == "__main__":
    main()

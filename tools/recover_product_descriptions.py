"""Compare blank catalog descriptions with the earlier UCI Online Retail II sheet."""

import argparse
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import openpyxl

from match_supplier_photos import CATALOG, normalize

SOURCE = "https://archive.ics.uci.edu/dataset/502/online+retail+ii"


def recover(sheet, missing):
    descriptions = defaultdict(dict)
    rows = sheet.iter_rows(values_only=True)
    header = tuple(next(rows))
    if header[:6] != ("Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price"):
        raise ValueError("Unexpected Online Retail II header")
    for _, code, description, quantity, _, price, *_ in rows:
        if code is None:
            continue
        sku = str(code).strip()
        if sku not in missing or not isinstance(description, str):
            continue
        if not isinstance(quantity, (int, float, Decimal)) or quantity <= 0:
            continue
        if not isinstance(price, (int, float, Decimal)) or price <= 0:
            continue
        name = description.strip()
        if normalize(name):
            descriptions[sku].setdefault(normalize(name), name)
    return descriptions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Official UCI Online Retail II ZIP")
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    missing = {code for code, description, *_ in json.loads(CATALOG.read_text(encoding="utf-8"))["rows"]
               if not description}
    with ZipFile(args.archive) as archive:
        workbook_name, = (name for name in archive.namelist() if name.lower().endswith(".xlsx"))
        with archive.open(workbook_name) as source:
            workbook = openpyxl.load_workbook(source, read_only=True, data_only=True)
            try:
                sheet = workbook["Year 2009-2010"]
                names = recover(sheet, missing)
            finally:
                workbook.close()
    accepted = {code: next(iter(values.values())) for code, values in sorted(names.items()) if len(values) == 1}
    conflicts = {code: sorted(values.values()) for code, values in sorted(names.items()) if len(values) > 1}
    unlocated = sorted(missing - names.keys())
    report = {"source": SOURCE, "sheet": "Year 2009-2010", "accepted": accepted,
              "conflicts": conflicts, "unlocated": unlocated}
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{len(missing)} blank codes, {len(accepted)} recovered, {len(conflicts)} conflicts, {len(unlocated)} absent.")


if __name__ == "__main__":
    main()

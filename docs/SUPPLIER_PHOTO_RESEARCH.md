# Zero-budget supplier photo investigation

## Supplier evidence

UCI describes the source as a UK giftware retailer and distributes transaction
data with stock codes and descriptions. The supplied workbook has no photo
catalog. The local data includes entries explicitly named Dotcomgiftshop Gift
Voucher. Rex London confirms it was previously named Dotcomgiftshop. Eight
supplier pages also agree on the exact historical SKU and product title or
variant. Together these identify Rex London as the strongest supplier lead,
although the UCI release does not formally name the retailer.

[UCI Online Retail](https://archive.ics.uci.edu/dataset/352/online+retail) ·
[Rex London rebrand](https://www.rexlondon.com/blog/dotcomgiftshop-changing-to-rex-london)

## Sources and reuse

| Source | Coverage or access | Reuse decision |
| --- | --- | --- |
| Rex London retail pages and indexed trade catalogs | Actual commercial photographs and supplier SKUs, including discontinued items. No openly reusable historical SKU-to-photo feed was located. | The retail terms require prior written permission for image use. Link to original product pages as evidence. |
| Rex London Stockist Resource Centre | Official product cutouts and lifestyle photographs. The supplier asks stockists to contact it for access. | Best lead for a single authorized bulk export. Confirm permission for this app, photo hosting and transformations. A stockist's access alone does not establish coverage for historical SKUs or a zero-cost agreement. |
| Rex London on Press Loft | Free access for eligible media users, with product cutouts and brand attribution. | Editorial or noncommercial usage. No general storefront license. |
| UCI Online Retail II | Same historical stock codes and an additional earlier year of product descriptions. | CC BY 4.0 for dataset metadata. Useful to recover names. No product photographs included. |
| SerpApi free tier | Authorized Google Images discovery. The published free tier currently offers 250 searches per month and requires an account key. | Discovery only. A result or thumbnail does not grant image republication rights. No API account or spending was used for this pilot. |
| Openverse and Wikimedia Commons | Open-license discovery. The previous image pilot found almost no relevant product matches. | Retain as a secondary source when an exact SKU or equivalent title can be verified at the source. |
| Awin and eBay | Product feeds or marketplace discovery under account, advertiser or marketplace terms. No accessible rights-cleared Rex export was located. | Program-specific authorization is required. No general permission to transfer listing photos into this catalog was established. |

[Rex terms](https://www.rexlondon.com/terms-use) ·
[Rex stockist resources](https://www.rexlondontrade.com/faqs) ·
[Press Loft image usage](https://help.pressloft.com/en/articles/1236483-using-images-from-press-loft-journalists) ·
[Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) ·
[SerpApi plans](https://serpapi.com/pricing) ·
[Openverse API](https://api.openverse.org/v1/) ·
[Awin image terms](https://success.awin.com/s/article/Can-I-use-any-images-from-the-advertiser-s-website?language=en_US) ·
[eBay API license](https://developer.ebay.com/develop/api-license-agreement)

## Pilot and operating the matcher

The pilot queried the public search index by each of 50 distinct stock codes,
restricted to Rex London, Rex London Trade and Dotcomgiftshop. It accepted
individual supplier pages only when their SKU and title or variant agreed.
The sample includes early catalog items and the historically documented red
Retrospot bag. It is a supplier discovery sample, not a catalog-wide coverage
estimate. See [the HTML report](supplier-photo-pilot.html) and
[the supplier evidence](supplier-photo-pilot-evidence.json).

Eight records matched supplier pages with photographs. All eight remain
pending usage permission, and 42 had no verified supplier page. The report
therefore links to eight supplier pages and embeds zero photographs.

The matcher joins an authorized supplier JSON export to the local catalog.
Each row needs `stock_code` and `description`. For an image the report also
requires an HTTPS `image_url` and `source_url`, an accepted `license`, a
`rights_url` and an `attribution`. The operator must verify the evidence
really covers this image and intended use before adding the license field.
Reviewed title equivalences retain their original source title and evidence.
Different variants sharing a photo URL are held for review. Confidence
expresses identity evidence only.

```powershell
.\.venv\Scripts\python.exe -B tools/match_supplier_photos.py --feed docs/supplier-photo-pilot-evidence.json --sample docs/supplier-photo-pilot-stock-codes.txt --report docs/supplier-photo-pilot.html
```

The optional `--recoveries` argument accepts the description recovery JSON.
After approval and receipt of an authorized feed, omit `--sample` to join all
catalog records in one offline pass. The matcher produces a report and does not
download, publish or persist images to a shared deployment.

To reproduce the product-only description recovery, download the official UCI
Online Retail II ZIP and pass it to `tools/recover_product_descriptions.py` with
an output JSON path. It checks the earlier year for exact stock-code matches
on positive-quantity and positive-price rows, keeps name conflicts visible,
and exports no customer or transaction identifiers.

The [recovery output](product-description-recovery.json) contains 102 names,
three conflicting codes and seven codes absent from the earlier-year lookup.

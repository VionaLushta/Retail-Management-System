# Illustrative product assets

These eight PNGs are AI-generated interpretations of product descriptions, not
verified photographs of the original products. Each is visibly labelled
"AI illustration" in the UI and has a descriptive alternative text. Exact colors,
shape, materials and styling are not verified product specifications.

The source is the user's Online Retail.xlsx, the public Online Retail dataset:
Chen, D. (2015), UCI Machine Learning Repository, DOI 10.24432/C5BW33, CC BY 4.0.
https://archive.ics.uci.edu/dataset/352/online+retail

| File / StockCode | Description |
| --- | --- |
| 85123A.png | WHITE HANGING HEART T-LIGHT HOLDER |
| 71053.png | WHITE METAL LANTERN |
| 84406B.png | CREAM CUPID HEARTS COAT HANGER |
| 84029G.png | KNITTED UNION FLAG HOT WATER BOTTLE |
| 84029E.png | RED WOOLLY HOTTIE WHITE HEART. |
| 22752.png | SET 7 BABUSHKA NESTING BOXES |
| 21730.png | GLASS STAR FROSTED T-LIGHT HOLDER |
| 22633.png | HAND WARMER UNION JACK |

The same local mapping is used by customer and staff views. Match both stock code
and normalized description; unmatched records retain the honest missing-image
placeholder. Never infer manufacture country from flags, descriptions or sales
country. The preview now contains all 4,070 distinct product codes, but only these eight
have generated illustrations. It contains no customer IDs,
personal data or real invoices. Preview IDs are local fixture identifiers, not
database IDs. Prices use the first positive historical row per code in workbook
order, with source-row provenance (132 codes without a positive price stay
unavailable), and are not declared current database prices.
Live prices always come from the authenticated API. Nothing here is imported
into PostgreSQL or used as an API failure fallback.

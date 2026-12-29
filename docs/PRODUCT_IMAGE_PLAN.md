# Product image matching plan

## Existing integration

The checked-in schema defines `public.products` with a bigint primary key,
stock code and nullable description. It contains no product-image table. The
staff and customer product APIs share the read-only product projection and
retain separate authorization checks. The frontend already shares
`ProductArt` across both catalogs, details and the cart. The pilot uses the
checked-in catalog preview, whose stock codes identify source products.

## Approval stages

1. Run a capped pilot against 20 distinct stock codes from the local preview.
   Show the original descriptions, candidate photographs, source pages,
   licenses, scores and unmatched or review outcomes. Search and storage for
   the full catalog require approval of the pilot.
2. After approval, validate the deployed schema through read-only metadata
   inspection. Stage and test an additive migration on a separate Neon branch.
   Create `product_images` with the requested columns, a foreign key to
   `products.product_id`, constrained statuses and scores, and a partial unique
   index allowing one published image per product. Track source file URL,
   attribution, license evidence, content hash and storage key alongside it.
   Keep job and candidate records separate so retries preserve published images.
3. Give a dedicated worker role SELECT on product identifiers and descriptions
   and scoped writes to the new image and job tables. Grant the existing API role
   SELECT on a published-image projection and extend its privilege-gate tests.
   Never grant retail-record writes. Run migrations through separate operator
   credentials. Extend the authenticated product response with an optional image
   field and use it in the shared React component.
4. Run a resumable batch worker with explicit search and spend caps, provider
   rate limits, bounded retries with Retry-After, and per-query caching.
   Normalize descriptions and search with stock code and name, then use a
   name-only fallback when necessary. Rank for product type, variant, color and
   material. Calibrate thresholds against pilot feedback. A non-generative
   image-text model can help compare candidates after source verification.
   Route unclear variants, absent names, suspected watermarks and weak matches
   to review. Use content and perceptual hashes to flag reuse across unrelated
   products. Report matched, unmatched, failed and pending-review counts.
5. Validate source licensing at the original record, retain attribution and
   evidence, and accept only rights that cover the intended use and WebP
   transformation. Keep images with uncertain rights unpublished. Fetch from
   vetted hosts with bounded time and bytes, reject private addresses and
   unsafe redirects, validate decoded format and dimensions, and transcode to
   WebP. Publish via a stable asset domain using immutable keys such as
   `products/{product_id}/{content_hash}.webp`. Use an idempotent publication
   step and keep DB and storage states recoverable after failure.

## Services and estimated costs

- Wikimedia Commons is a keyless pilot source with file-level license metadata.
  Openverse is another licensed-media discovery source. Catalog SKU coverage may
  be low. A supplier feed with documented reuse rights is the preferred way
  to improve coverage.
- SerpApi can add Google Images discovery after a spending cap is approved.
  Search results need independent license verification. One to two queries per
  product means 4,070–8,140 searches before retries and search-cache savings.
  The current $75/month plan includes 5,000 searches and the $150/month plan
  includes 15,000. The free plan includes 250 searches per month, enough for
  a 20-product Google Images pilot if a key is available. Image licensing
  charges and human review are separate from search costs.
- Cloudflare R2 Standard is a shared storage option. At 150 KB per image,
  4,070 WebPs total about 0.61 GB. Storage is about $0.01/month at the list
  rate before any free allowance. Request charges depend on traffic.

Links: [Wikimedia API](https://www.mediawiki.org/wiki/API:Imageinfo),
[Openverse](https://api.openverse.org/v1/),
[SerpApi pricing](https://serpapi.com/pricing),
[R2 pricing](https://developers.cloudflare.com/r2/pricing/).

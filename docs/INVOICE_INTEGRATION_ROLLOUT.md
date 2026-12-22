# Invoice integration and database rollout review

## Candidate and ownership

The original integration was based on 70bf399; the current integration includes c4eba9e from main and d289744 from the invoice review branch. The feature history at e13f183 remains available with its original eight commits. The common base is 3530e03. The overlapping paths were reviewed for account/runtime permissions, order and inventory state, finance, API routes and schemas, customer workflows, routing and presentation, tests, docs and lab tooling. Preserve the main version of the writer and reader policies, communication, pricing, inventory, analytics, logistics, production security and payment ledger. Carry the feature's scoped invoice access, complete invoice presentation, reauthorization for exports, address validation and isolated lab fixes into the main operational model. The legacy invoice migrations and frontend PDF library are superseded by the 018 operational invoices and server-side ReportLab renderer.

The operational order ID and current shipment assignment remain the authority for invoice access. Supervisor has the existing read-only invoices permission. Courier can read invoices of current assignments, and cannot post payments or refunds. Payment Admin billing identity remains withheld. All roles use the same invoice snapshot and immutable payment ledger.

## Review of the 28 overlapping paths

| Paths | Integration decision |
| --- | --- |
| README.md, docs/API_CONTRACT.md, docs/openapi.json | Preserve the main release instructions and API contract, regenerate the OpenAPI snapshot for checkout and invoice access. |
| backend/account_database.py, backend/account_schemas.py, backend/neon_runtime.py, backend/main.py | Retain main's protected runtime, writer allowlists and routers. No parallel database or new privileges for invoice viewing. |
| backend/finance.py, frontend/src/pages/LiveFinance.jsx | Retain main's operational payment ledger and separate currency/BI reporting. |
| backend/order_email.py, frontend/src/pages/Login.jsx | Retain notification and authentication paths. Block SMTP in the isolated harness. |
| backend/orders.py, backend/schemas.py, backend/routes.py | Adapt structured EUR input and preserved order details within the existing checkout. Preserve historical read models and main payment paths. |
| backend/permissions.py, frontend/src/services/policy.js | Retain documented role permissions, add assignment-scoped Courier and documented Supervisor access at the existing operational invoice endpoint. |
| backend/test_accounts.py, backend/test_fixtures.py, backend/test_orders.py, frontend/tests/app.test.jsx | Retain main regression coverage and extend the existing disposable and browser harnesses for the invoice and EUR cases. |
| frontend/src/components/UI.jsx, frontend/src/hooks/useResource.js, frontend/src/pages/CustomerManagement.jsx | Preserve current components, data handling and linked customer history. |
| frontend/src/pages/Logistics.jsx, frontend/src/pages/OrderHistory.jsx, frontend/src/routes/AppRoutes.jsx, frontend/src/services/api.js | Preserve main routing, delivery and history, reuse the existing operational invoice API and routes. |
| frontend/src/pages/StorePages.jsx | Preserve quote, cart and promotions, add canonical municipality and house number validation. |

## Active schema readiness

Production inspection on 22 December 2026 found the PR #2-style inventory family, including the inventory ledger and legacy WEB invoice linkage. It had six WEB invoices, no RMS invoices and zero linked payment rows in the aggregate query. An applied-migration checksum register was not independently verified. Select the PR #2-compatible release manifest after the DBA confirms ownership and checksums. Do not apply the alternative main 007/016 inventory family or repeat the already-present PR #2 inventory operations.

Recheck partial 004 team grants, 005 order-history read grants, missing 006 expenses, 008 catalog revision, 009 customer revision, existing 009 logistics, 010 Kosovo/currency and 010 report grants. Then review missing 011 persistent security, 012 communication, 013 pricing, 014 BI, 015 returns, 017 runtime grants, 018 operational finance/couriers, 019 folders and 020 customer experience. Follow the full filenames and dependency order in the PR #2 manifest. 006 illustrated-product activation stays outside the rollout.

017 must revoke table-wide SELECT on inventory_adjustments from retail_api_readonly and grant the ten reviewed columns. It must also grant USAGE on inventory_adjustments_adjustment_id_seq to retail_account_writer. The latter was absent in production and is required for manual stock audit inserts. The narrow login repair changes only reader privileges. Both grants remain subject to DBA approval on the live target.

018 performs the cutover of WEB and RMS order-linked invoices, retires the old issuance/collection paths and preserves historical imports. Follow PAYMENT_RECONCILIATION_018.md, verify the six legacy references, amounts and evidence immediately before cutover, and abort on ambiguous data. Existing row counts alone cannot certify historic payment evidence. Do not use the previous e13f183 rollout package against this schema.

The proposed 021 address-validation trigger is a separate reviewed artifact under database/rollout. It validates new or changed EUR addresses and preserves the ability to update the status of preexisting orders with municipality-only snapshots. The application validates the canonical municipality, matched city, house number, postal code and phone. The proposal is not part of the execution manifest until approved. No production migrations are authorized by this document.

Before production approval, verify a current backup and isolated restore, coordinate deployment and old writers, review 018 payment reconciliation, recheck exact grants, identities and migration checksums, and run smoke tests in the authorized target. Do not enable the 144 products or insert synthetic production data.

## Follow-up integration of c4eba9e

The two branches are preserved as merge parents. The combined checkout retains verified coupon discounts, canonical EUR delivery details, the complete normalized address snapshot, currency-specific catalog prices, separate delivery fees, optional carrier selection and tracking, and invoice authorization. Coupon discounts reduce each unit price before multiplying by quantity; delivery fees are excluded. The stored discounted unit prices and totals are the invoice source. A retry reuses the original snapshot. The EUR history response explicitly accepts the stored regular EUR price, while checkout input keeps the strict order-item schema.

The latest main adds local SQLite coupons, ratings and staff activity, delivered-sales exports, language/theme preferences, and optional carrier support. Preserve and separately back up `local-artifacts/store.sqlite3` for each local installation when applicable. These tools are intentionally local-development features; production keeps them disabled. Delivered-sales exports are delivered order totals, not confirmed collections. Keep the existing operational ledger as the authority for recorded payments and refunds.

### Updated database sequence

- The active 004-020 migration tree is identical at 70bf399, c4eba9e and d289744. Select the existing PR2-compatible manifest for production after comparing the applied object inventory and checksums. Do not execute the alternative main 007/016 inventory family, the old standalone invoice migration, the 144-product activation script, or the superseded audit branch migration sequence.
- Production's read-only catalog review confirms the optional `tracking_id` and `dispatch_state` columns, expanded courier constraint, dispatch consistency constraints, and the writer's SELECT/UPDATE column privileges. No existing orders have a dispatch state or tracking ID. Preserve these objects; do not reapply historical `6e1dd9a:database/migrations/011_carrier_dispatch.sql`. Environments without this optional schema keep the three test carrier options. The external DHL worker is not enabled; any activation requires a separate reviewed deployment and credentials.
- Reconcile partial 004 team management and 005 history grants before 006 expenses; keep existing PR2 inventory objects; then apply the reviewed missing 008 catalog, 009 customer, existing 009 logistics verification, 010 report grants and 010 Kosovo/EUR in manifest order. Apply missing 011 persistent security, 012 communication, 013 pricing, 014 BI, 015 returns, 017 least-privilege inventory grants, 018 operational finance/couriers with signed evidence, 019 folders and 020 customer experience. Verify every existing object before considering a migration applied, and do not rerun partial migrations blindly.
- Production still lacks the EUR currency column and constraint, operational invoices, persistent sessions, expenses, catalog/customer revisions, communication, pricing audit, returns and wishlist. 017 still has broad inventory reader SELECT and lacks writer sequence USAGE. Six WEB invoices remain. Before 018, repeat the read-only reconciliation, obtain finance sign-off, record a fresh backup and prove a restore. Preserve original WEB numbers, dates, lines and payment evidence.
- Apply the separately reviewed 021 address validation only after 010 and the compatible 018-020 sequence; use the protected manual branch-guarded copy for the approved target. The 021 commit is a proposal and remains outside the execution manifests. No new production SQL is authorized by the merge.

Release remains gated on a fresh production backup and isolated restore, exact schema/grant verification, finance reconciliation, external deployment confirmation and post-migration smoke checks. The known GitHub workflow runs CI on main push and PRs; external hooks are unverified.

## Rehearsal follow-up: CRUD privileges
The protected Neon runtime authenticated both production-equivalent roles on the independently verified rehearsal endpoint. Real API testing exposed two issues missed by the prior local owner-backed fixture: missing identity sequence USAGE for product/customer creation, and whole-row product JSON in the writer's RETURNING expression. The 022 proposal grants USAGE only on products_product_id_seq and customers_customer_id_seq to retail_account_writer, checks both CRUD INSERT privileges and rejects added sequence access for retail_api_readonly. Rehearsal received the separately guarded repair manually. The code projects only readable catalog fields in product mutations and preserves the historical optional column behavior. No extra SELECT privileges are required.

For production, use the reviewed 586e612 migration package, plus the separately guarded 022 repair after the catalog/customer migrations and before re-opening writers. Run the final postflight and check both new sequence grants. The existing migration manifest is unchanged; 021 and 022 are separately reviewed proposals requiring production approval. No protected production credentials, Neon identifiers or private reconciliation records belong in Git.

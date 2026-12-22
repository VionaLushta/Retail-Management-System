# Invoice integration and database rollout review

## Candidate and ownership

The integration is based on 70bf399. The feature history at e13f183 remains available with its original eight commits. The common base is 3530e03. The overlapping paths were reviewed for account/runtime permissions, order and inventory state, finance, API routes and schemas, customer workflows, routing and presentation, tests, docs and lab tooling. Preserve the main version of the writer and reader policies, communication, pricing, inventory, analytics, logistics, production security and payment ledger. Carry the feature's scoped invoice access, complete invoice presentation, reauthorization for exports, address validation and isolated lab fixes into the main operational model. The legacy invoice migrations and frontend PDF library are superseded by the 018 operational invoices and server-side ReportLab renderer.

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

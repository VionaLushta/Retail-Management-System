# Final release handover

Release branch: `release/retail-operational-completion`. This freeze extends the published baseline `bb15b13`. The current candidate is local. [Draft PR #5](https://github.com/VionaLushta/Retail-Management-System/pull/5) is the review target after approval to push. [PR #2](https://github.com/VionaLushta/Retail-Management-System/pull/2) remains open independently.

## Installation and university demo

Use Python 3.12 and Node.js 22 with the committed dependency locks. From the repository root on Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
npm.cmd --prefix frontend ci
.\.venv\Scripts\python.exe -B -m tools.run_tests --offline
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

For an independent presentation profile, build the demo into an ignored directory. Run on loopback with no database, credentials or API proxy required:

```powershell
Set-Location frontend
$env:VITE_DATA_MODE = 'demo'
npm.cmd run build -- --outDir ../local-artifacts/university-demo --emptyOutDir
Remove-Item Env:VITE_DATA_MODE
npm.cmd run preview -- --outDir ../local-artifacts/university-demo --host 127.0.0.1 --port 4173
```

Open `http://127.0.0.1:4173`. Show the **DEMO DATA** label, the catalog and the read-only/demo role boundaries. Catalog rows are from the published Online Retail catalog preview. Demo identities, transactions and statistics are synthetic. For live-only capabilities, use the screenshots or the disposable authenticated rehearsal below. Messaging, wishlists, preferences and location must not be presented as operating on demo fixtures. Keep the demo output separate from the live production build and remove any Vite demo setting before building live.

```powershell
$env:RETAIL_TEST_BROWSER = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
.\.venv\Scripts\python.exe -B -m tools.verify_bi_staging --postgres-bin 'C:/Program Files/PostgreSQL/18/bin' --profile main --full-suite --browser --load-orders 50000
.\.venv\Scripts\python.exe -B -m tools.verify_bi_staging --postgres-bin 'C:/Program Files/PostgreSQL/18/bin' --profile pr2
$env:RETAIL_COMMUNICATION_BROWSER = '1'
.\.venv\Scripts\python.exe -B -m tools.verify_communication --pg-bin 'C:/Program Files/PostgreSQL/18/bin'
```

Restart from the repository root for these commands. The tools start and stop their own PostgreSQL processes. Evidence generated under `local-artifacts/` stays local. See the [architecture and ERD](RELEASE_CANDIDATE.md#architecture), [API contract](API_CONTRACT.md), [OpenAPI snapshot](openapi.json), [functional audit](FUNCTIONAL_AUDIT.md) and [customer experience notes](CUSTOMER_EXPERIENCE.md).

## Database sequence and recovery

1. Approve the target and inventory its applied filenames and checksums. Generate the local plans with `python -B -m tools.plan_database_release --profile main` and `--profile pr2`. Match [main](../database/release/main-manifest.sha256) or [PR #2](../database/release/pr2-staging-manifest.sha256) to the target. The two 007 inventory families are alternatives. PR #2 uses its associated 008–010 files and skips the main-profile 016 ledger file. 006 illustrated-product activation is an optional data operation outside both plans. Apply only missing approved files in manifest order. A checksum discrepancy or unknown alternate profile is a stop condition.
2. Grant this target's backup principal only approved connectivity, schema, relation and sequence read access. Review and run the existing [proposed DBA grants](../database/release/backup_reader_grants.sql) only with approval. Store credentials in an ACL-protected libpq service/passfile or the host secret store. Use the [backup and recovery runbook](BI_RELEASE_SECURITY.md#backup-restoration-and-scheduling) and the `tools.backup_database` command with the exact approved service, database and encrypted destination. Verify its target and TLS before running. Save the artifact hash and restore with `pg_restore --exit-on-error --dbname=<isolated-restore-database> <encrypted-backup-export>` on a separate isolated host or instance after provisioning required roles. Compare counts and aggregate EUR ledger balances against the backup point, verify invoice numbers, sequences, returns and representative permission boundaries, then record actual restoration time.
3. Freeze operational writes for cutover. Reconcile WEB and RMS invoice references and payment evidence using the [018 checklist](PAYMENT_RECONCILIATION_018.md). Prepare the reviewed session-local reconciliation table and run 018 in that same DBA session with stop-on-error. Abort on ambiguity, mismatched amounts or an already-applied different checksum. Choose the approved profile before continuing.
4. Apply 019 after communication schema 012. Apply 020 after 019 and the existing order, pricing and shipment schema. Verify that ownership and reader/writer permissions work for each new endpoint, and test preferences, favorites, tracking, receipt uniqueness and historic GBP separation. Retain the archive until release and recovery sign-off.
5. On failure, freeze writes, preserve the failed database and the post-cutover event window, and revert the application only if the approved prior app can run with the current schema. Leaving additive schema in place preserves user-created data. For incompatible schema or financial defects, restore the approved backup into a separate instance and reconcile all later writes with the DBA before switching endpoints. Never replay a payment or refund through the API to reconstruct the ledger. Resume traffic only after owner sign-off.

## Hosting, SMTP and GPS

Provision the dedicated Windows service account, approved direct database endpoint, pinned DPAPI reader configuration and separate restricted writer secret. Use [production.env.example](../deploy/production.env.example) and [Caddyfile.example](../deploy/Caddyfile.example) as templates. The edge must serve the live SPA and the API on the same canonical HTTPS origin with loopback-only FastAPI. Adapt the example static asset path to the Windows host. Keep public docs and readiness private, and verify certificates, HTTP redirect, cookie security, rejected foreign Origin, sign-in, logout and host configuration. Set `FRONTEND_URL` to the same approved HTTPS origin. Inject the writer and Gmail secrets through the host process secret store. Keep the database backup role separate. Verify monitoring, thresholds, and the approved backup schedule. The protected runtime contract and commands are in the [production blocker review](PRODUCTION_BLOCKER_RESOLUTION.md#protected-hosting-profile).

In approved staging, enable Gmail using a controlled sender and recipient, then run `python -B -m backend.smtp_probe` interactively under the service identity. Confirm inbox delivery separately. Test a login alert, password reset with a correct origin and one-use token, order and delivery mail while enabled, and suppression after disabling those categories. Verify security mail continues. Keep credentials, email contents and reset tokens out of logs and issue comments.

Use a real phone on the staging HTTPS origin with separate courier and owning customer sessions. On an active assigned delivery, deny the permission prompt and confirm no position appears. Then consent, share once, and verify visibility for only allowed readers. Check expiration, explicit stop, reassignment and completion. Record OS, browser, time and pass/fail without retaining coordinates. See [customer experience verification](CUSTOMER_EXPERIENCE.md#external-verification).

## Team compatibility and draft PR

Remote refs were read without publishing. Main was `a8fbfa8`; PR #2 `5dfe7f4`; invoice/courier/EUR `e13f183`; logistics `0702ace`; account-role `581bddd`; account-email `a95b511`; Super Admin `3530e03`. The main and PR #2 manifest rehearsals validate schema compatibility for the selected profile, including the PR #2 legacy payment transition. The complete alternate `e13f183` schema is not a certified production migration profile. Logistics and invoice branches with branch-only commits require team review for future changes. Importing an entire competing branch during freeze would risk replacing the selected implementations.

Draft PR body for the existing [PR #5](https://github.com/VionaLushta/Retail-Management-System/pull/5):

> Freezes the existing Retail Studio release candidate. Consolidates authenticated Communication Center folders, notifications and attachments, PostgreSQL wishlists, account notification preferences and permission-scoped delivery tracking. Adds migrations 019 and 020 to both approved manifests. Defers the demo data and heavy workspaces from the live entrypoint, verifies both PostgreSQL profiles, and documents release, demonstration and rollback procedures. Production remains gated on DBA reconciliation and backup, target configuration, Gmail, device GPS and accessibility sign-off. See the final handover for evidence.

## Owner actions and estimates

| Owner | Required action | Estimate |
| --- | --- | --- |
| Release owner | Approve publishing this exact local candidate. Push the current branch with `git push origin release/retail-operational-completion`, update draft PR #5 with this handover and request reviewers. Keep it draft until sign-off. | 10–15 min |
| Team reviewers | Review PR #5 alongside PR #2, confirm that no branch-only change must enter the freeze and select the inventory profile. | 30–60 min |
| DBA and finance owner | Confirm applied checksums, audit the existing payment receipt evidence, choose the matching manifest and sign the reconciliation register. | 60–120 min, longer if evidence is ambiguous |
| DBA | Approve least-privilege grants, take the active backup, restore into isolation, compare ledger and sequences, and rehearse the migration with retained writes. | 60–120 min plus archive transfer |
| Hosting owner | Configure the Windows service, TLS, same-origin edge, restricted identities, monitoring, backup jobs and manual GitHub production review. | 60–120 min |
| Gmail owner and QA | Authorize the staging sender and inbox, run SMTP and business event checks. | 20–40 min |
| QA | Run the physical GPS test and keyboard, contrast and screen-reader checks against hosted staging. | 45–90 min |
| DBA or QA | Provision the exact PostgreSQL 18.7 lab and run its approved harness. | 30–60 min after provisioning |
| Project owner | Separately approve maintenance, merge, active migration and production deployment after the evidence is reviewed. | 15–30 min for sign-off; schedule the cutover separately |

The build and disposable releases are intended for review. Production remains **NO-GO** until the active-target, external-service and accessibility gates above are signed off.


## Recorded freeze verification

| Check | Result |
| --- | --- |
| Backend, complete read-only runner on disposable PostgreSQL 18.6 | 434 reported, 432 passed and two conditional skips. Nine bootstrap tests passed in their own disposable lab. The exact 18.7 harness still requires an approved environment. |
| PostgreSQL main and PR #2 | 26 and 28 manifest entries matched their committed checksums. Both profiles applied through 020 and passed operational integration. PR #2 also exercised the legacy receipt cutover and checked ETA write and courier read permissions. |
| Authenticated browser | 62 route and control checks across six workspaces. A separate Communication Center check verified stored messages and attachments, isolation, order links, polling, logout and reload. |
| Frontend | 56 tests passed. The live entrypoint went from 768.97 to 345.75 kB, from 236.20 to 106.34 kB gzip. Vite produced no large-chunk warning. |
| Backup and load rehearsal | Restored the dedicated-reader backup of a disposable 50,000-order lab and compared ledger and invoices exactly, plus return/order counts and sequence state. At eight workers, 32 report/inventory reads measured p50 1163.0 ms and p95 2013.1 ms. |
| Mail | 24 SMTP and template tests passed with a test transport. Provider delivery remains pending. |
| Source and artifacts | A filename and pattern sweep found no backup, credential or private environment artifact in the candidate. Candidate matches were test literals, environment lookups and placeholders. Generated lab files, screenshots and demo output remain ignored. |

The authenticated checks cover selected responsive and accessibility behavior. A physical-device test, hosted edge validation and broader accessibility sign-off remain required. Attachment checks validate format, size and participant access. Malware scanning remains unavailable.

# Database maintenance: not teammate setup

The verified main database already contains 25,851 invoices and 538,438 items.
Do not initialize, migrate, truncate, restore over, or re-import it for development.
Teammates use offline tests and, when approved, a shared Backend API. They do not
need PostgreSQL binaries, the source XLSX/ZIP or private execution reports.

| File | Purpose / safety boundary |
| --- | --- |
| `schema.sql` | Schema-only PostgreSQL 18 export; no data. Never applied by startup. |
| `staging_import.py` | Staging policy, exact mappings, schema reconciliation and isolated-only guard. |
| `full_import.py` / `plan_full_import.py` | SELECT-only planning; stdout output, no automatic import. |
| `production_import.py` | Separate owner-only preflight/execution gate with pinned identity, backup, baseline, reviewed hashes and atomic reconciliation. Not a fresh-clone setup command. |
| `import_data.py` | Historical XLSX analysis / bounded trial workflow. Uses older baselines/column assumptions; retain for evidence, do not use for current onboarding/import. |
| `POSTGRESQL_SECURITY_PLAN.md` | Historical operator review procedure; not an executable role-provisioning script. |
| `test_*.py` | Fixture/mock-based policy and authorization tests; no real import. |

The staging policy preserves repeated rows, signed quantities, cancellation
prefixes, zero prices and exact historical prices. It excludes complete invoices
with reviewed date/price conflicts, retaining their rows in staging. Existing
customers/products are reused without modification. Source row IDs are preserved.

Runtime code and maintenance tools have different trust boundaries. Keep operator
credentials, bootstrap credentials and restricted runtime credentials separate.
Do not put maintenance commands into CI deployment steps.

The production execution guard requires the original empty-invoice baseline and
therefore deliberately refuses a second production import after completion.
Post-import idempotency is inspected with read-only staging reconciliation, not
by retrying a write command. After connection loss or an uncertain commit, stop
and inspect read-only; identity sequences may advance even if rows roll back.

Private backups, hashes and full verification reports remain outside Git. The
verified original backup predates the transaction import and has empty invoice
tables. A future populated shared-development copy needs a separately approved
post-import backup/copy and restore verification. Do not copy production database
credentials into teammate configuration or bypass pinned production guards for a
cloud database. Cloud setup and role changes remain separate approvals.

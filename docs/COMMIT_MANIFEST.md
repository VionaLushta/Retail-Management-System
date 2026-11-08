# Exact candidate commit manifest

These 46 files form the proposed current tree. All are explicitly staged for review; no commit or push is authorized by this manifest.

## Files to include

- `.env.example`
- `.gitignore`
- `README.md`
- `backend/README.md`
- `backend/__init__.py`
- `backend/auth.py`
- `backend/bootstrap_admin.py`
- `backend/database.py`
- `backend/main.py`
- `backend/requirements-dev.txt`
- `backend/routes.py`
- `backend/schemas.py`
- `backend/test_api.py`
- `backend/test_auth.py`
- `backend/test_bootstrap.py`
- `backend/test_fixtures.py`
- `backend/test_schema_mapping.py`
- `database/POSTGRESQL_SECURITY_PLAN.md`
- `database/README.md`
- `database/__init__.py`
- `database/full_import.py`
- `database/import_data.py`
- `database/plan_full_import.py`
- `database/production_import.py`
- `database/schema.sql`
- `database/staging_import.py`
- `database/test_production_import.py`
- `database/test_staging_import.py`
- `docs/API_CONTRACT.md`
- `docs/BACKEND_ONBOARDING.md`
- `docs/COMMIT_MANIFEST.md`
- `docs/FRONTEND_ONBOARDING.md`
- `docs/PUBLICATION_READINESS.md`
- `docs/TESTING.md`
- `docs/examples/auth-user.json`
- `docs/examples/customers-page.json`
- `docs/examples/empty-page.json`
- `docs/examples/error.json`
- `docs/examples/invoice-detail.json`
- `docs/examples/invoices-page.json`
- `docs/examples/products-page.json`
- `docs/openapi.json`
- `frontend/.env.example`
- `frontend/README.md`
- `requirements.txt`
- `tools/run_tests.py`

## Old tracked paths removed from the current tree

Source files under the old nested directory are represented by the root backend/ and database/ files above. Dataset, cache and generated-report removals affect Git tracking; private local/preservation copies remain. Existing history is unchanged.

- `Retail-Management-System/backend/README.md`
- `Retail-Management-System/backend/__pycache__/auth.cpython-314.pyc`
- `Retail-Management-System/backend/__pycache__/bootstrap_admin.cpython-314.pyc`
- `Retail-Management-System/backend/__pycache__/database.cpython-314.pyc`
- `Retail-Management-System/backend/__pycache__/main.cpython-314.pyc`
- `Retail-Management-System/backend/__pycache__/routes.cpython-314.pyc`
- `Retail-Management-System/backend/__pycache__/schemas.cpython-314.pyc`
- `Retail-Management-System/backend/__pycache__/test_api.cpython-314.pyc`
- `Retail-Management-System/backend/__pycache__/test_auth.cpython-314.pyc`
- `Retail-Management-System/backend/__pycache__/test_bootstrap.cpython-314.pyc`
- `Retail-Management-System/backend/auth.py`
- `Retail-Management-System/backend/bootstrap_admin.py`
- `Retail-Management-System/backend/database.py`
- `Retail-Management-System/backend/main.py`
- `Retail-Management-System/backend/requirements-dev.txt`
- `Retail-Management-System/backend/routes.py`
- `Retail-Management-System/backend/schemas.py`
- `Retail-Management-System/backend/test_api.py`
- `Retail-Management-System/backend/test_auth.py`
- `Retail-Management-System/backend/test_bootstrap.py`
- `Retail-Management-System/database/PENDING_DATA_ISSUES.md`
- `Retail-Management-System/database/POSTGRESQL_SECURITY_PLAN.md`
- `Retail-Management-System/database/__pycache__/full_import.cpython-314.pyc`
- `Retail-Management-System/database/__pycache__/import_data.cpython-314.pyc`
- `Retail-Management-System/database/compatibility_report.json`
- `Retail-Management-System/database/dataset_report.json`
- `Retail-Management-System/database/dry_run_report.json`
- `Retail-Management-System/database/full_import.py`
- `Retail-Management-System/database/full_import_execution_report.json`
- `Retail-Management-System/database/full_import_plan_report.json`
- `Retail-Management-System/database/import_data.py`
- `Retail-Management-System/database/plan_full_import.py`
- `Retail-Management-System/database/schema.sql`
- `Retail-Management-System/database/schema_report.json`
- `Retail-Management-System/database/trial_import_report.json`
- `Retail-Management-System/requirements.txt`
- `online+retail (2).zip`

## Validation for this candidate

- Offline suite: 120 tests run, no failures; 5 PostgreSQL cases excluded; bootstrap lab class skipped.
- Full suite: 125 tests run, no failures; bootstrap lab class skipped (no authorized lab account writes).
- OpenAPI snapshot equals app.openapi(); 7 synthetic examples validate against response models.
- Runtime/authentication/importer source, .env and schema.sql remain unchanged.
- Final credential/history and database-preservation checks are recorded in the P0 completion report.

Shared hosting, individual accounts and a runnable frontend starter remain separate approval/implementation steps. They do not prevent publication of this reviewed local source tree.

# Backend

Start with [Backend onboarding](../docs/BACKEND_ONBOARDING.md),
[API contract](../docs/API_CONTRACT.md) and [testing](../docs/TESTING.md).

The application is `backend.main:app`. The approved local launcher is
`python -B -m backend.main`, binding only `127.0.0.1:8000`, with proxy-header
trust disabled. Swagger is `/docs` and the generated schema is `/openapi.json`.
`APP_ENV` currently accepts only `development`, `local` or `test`.

Application sessions are stored in memory in one process. Every protected
request re-reads the real user's activation and role. Passwords use Argon2id;
session cookies are HttpOnly, SameSite=Strict, and local-development-only
(`secure=False`). No CORS origins are enabled, and authentication requires a
matching Origin when supplied. Do not expose this launcher publicly or assume
that changing its bind address is sufficient for shared hosting.

The root `.env` is optional for offline work. Live database dependencies enforce
READ ONLY, SELECT-only credentials and timeouts. `API_PGUSER` / `API_PGPASSWORD`
override operator credentials. Do not grant write privileges to the API role to
work around its privilege gate. Runtime database name is currently fixed to
`retail_management_db`.

There are no default application accounts. `bootstrap_admin.py` is an
operator-only, explicitly gated tool. It requires a separately provisioned
restricted bootstrap role, an empty users table, interactive hidden passwords,
and a literal confirmation. Do not run it as part of onboarding or use the
database operator/runtime role with it. The historical role/privilege procedure
is in [the security plan](../database/POSTGRESQL_SECURITY_PLAN.md); its current
target and prerequisites must be reviewed before any authorized future use.

Backend/Frontend must jointly review any change to hosting, cookies, trusted
proxies, origins, sessions or role behavior. P0 collaboration preparation does
not make those changes or provision users.

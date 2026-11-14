# Frontend developer onboarding

The React/Vite application is implemented in `frontend/`. Start with the
[frontend README](../frontend/README.md) for exact installation, demo/live modes,
role mapping, proxy design, limitations and verification commands.

No PostgreSQL installation, import, dump or database credentials are needed for
frontend development. Use explicit synthetic demo mode for visual work. Live
sign-in requires an existing authorized application account and separately started
secure local backend. Never substitute fixtures automatically after API failure.

The same-origin Vite proxy preserves browser Host and Origin and binds only to
127.0.0.1. It does not change backend authentication or permissions. Customer catalog access now uses authenticated read-only catalog routes.
Write operations, expenses and checkout still require future approved backend
endpoints. Expense Manager is synthetic-only; payment_admin retains its
existing meaning and permissions.

Consult [API_CONTRACT.md](API_CONTRACT.md) and the OpenAPI snapshot for data shapes.
Prices/totals are decimal strings, historical invoice prices are distinct from
current catalog prices, and nullable historical identity fields must stay honest.
Do not add inventory, invoice status, personal records or financial results that
the API does not provide. No real credentials belong in frontend variables.

Use the frontend component/browser tests and synthetic backend proxy-contract
tests before review. Live authenticated E2E remains a separate operator task.

# Frontend developer onboarding

No PostgreSQL installation, import script, database dump or database credentials
are required for frontend work. Access to real data will be through an approved
shared FastAPI API and an individual application account.

## Start immediately with the contract

After the owner publishes this reviewed layout:

```powershell
git clone https://github.com/VionaLushta/Retail-Management-System.git
cd Retail-Management-System
git switch -c frontend/initial-setup
```

1. Read [API_CONTRACT.md](API_CONTRACT.md) and import `docs/openapi.json` into
   your preferred API/schema tooling, or inspect it as JSON.
2. Use `docs/examples/` as synthetic UI/mock payloads. They are not real database
   records or credentials and do not create a login account.
3. Plan product, customer and invoice tables, invoice details, pagination, search,
   login/expiry states, missing-data labels, empty/error views and role-based UI.
4. Agree with the team on a frontend framework/package manager and Node version,
   then propose a starter inside `frontend/`. None has been selected or installed.

There is no package.json yet: `npm install` / `npm run dev` are not currently
valid startup instructions. Frontend scaffolding is a separate implementation
decision; P0 supplies the workspace and contract rather than inventing an app.

## When shared access is approved

The owner will provide a public API base URL (not a database URL), an individual
application account and documented local/preview authentication behavior.
Frontend public environment variables may contain the API URL only. Never put
database passwords, operator secrets or service-role keys into bundled code.
`frontend/.env.example` is currently a commented design example, not runtime config.

Current auth is same-origin and local-only. CORS is disabled; the cookie uses
SameSite=Strict and is scoped to `/api`. An arbitrary localhost UI cannot simply
call a future hosted API and expect login cookies to work. Prefer a reviewed
same-origin UI/API deployment or explicitly approved development-proxy/origin
design. Do not remove origin checks, spoof roles or ask for database credentials
to work around this boundary.

Use `credentials: 'include'` for authenticated fetches only once the approved
same-origin/origin policy is available. Handle 401 by showing login/expiry UI,
403 as lack of permission, 422 as invalid input, 429 as throttling, and 503 as
temporary database unavailability. Do not assume every upstream proxy error is JSON.

## Data rules

- Treat prices/totals as exact decimal strings; use an appropriate decimal
  representation for calculations, not binary floating-point arithmetic.
- Do not substitute product catalog prices for historical line prices.
- Display null names/contact fields honestly; do not fabricate customer identities.
- Preserve cancellation prefixes, negative quantities, zero-price lines and repeats.
- Source customer IDs are strings; leading zeros matter.
- Invoice dates are naive historical timestamps, not UTC instants.
- Imported products can be inactive; do not silently hide all historical records.

Coordinate contract changes with Backend and use pull requests. Payment writes,
user management, remote hosting and account provisioning remain future scope.

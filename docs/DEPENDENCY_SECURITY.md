# Dependency security verification

Baseline: `1a65eb4`, branch `feature/dependency-security`.

## Changes

| Package | Before | After |
| --- | --- | --- |
| react-router-dom | 7.18.4 | 7.18.5 |
| react-router (transitive) | 7.18.4 | 7.18.5 |
| vite | 6.4.5 | 6.4.6 |
| jsdom | 26.1.0 | 27.1.0 |
| parse5 (transitive) | 7.x | 8.1.1 |

The jsdom 27.1.0 upgrade permits the fixed parse5 8.1.1, avoiding the much larger jsdom upgrade proposed by npm audit. The lockfile records the resolved dependencies. No forced audit fix was used.

Advisories: [React Router DoS](https://github.com/advisories/GHSA-2rq8-3rm6-2w8f), [React Router prototype pollution](https://github.com/advisories/GHSA-qhgm-jj2j-75wj), [Vite RCE](https://github.com/advisories/GHSA-p4f5-76q4-ffq7), [parse5 DoS](https://github.com/advisories/GHSA-wp8c-jm64-5g84).

## Runtime and continuous integration

Use Node 22.24.0, recorded in `.node-version` and `frontend/package.json`. GitHub Actions reads `.node-version` and runs the audit against the full installed dependency tree, including development dependencies. An advisory at low severity or above fails the check. Existing offline backend, frontend, build and migration-plan steps remain enabled.

From the frontend directory with the specified Node version installed:

```sh
node --version
npm ci
npm audit --audit-level=low
npm test
npm run build
```

## Local evidence

- Node 22.24.0 and npm 11.12.1: clean installation succeeded.
- npm audit: five affected packages (four high, one critical) before the changes, zero reported vulnerabilities afterwards.
- Frontend: 56 passed, zero failed or skipped.
- Production build: passed; the existing mixed static/dynamic import warning for OperationalOrders.jsx remains. npm also reports a transitive whatwg-encoding deprecation warning.
- Backend offline regression (Python 3.12): 439 tests, 437 passed, two existing opt-in skips. The first concurrent run encountered four timing-related fingerprint supervisor failures/errors; the sequential full rerun passed in 68.442 seconds.

The vulnerability result reflects the registry response at verification time, 2026-12-23. The change has been tested locally; GitHub Actions will verify the new configuration after authorized publication. No application feature, production database or remote branch was modified.

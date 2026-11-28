# Publication review

This is a local preparation checkpoint, not permission to commit, push, deploy,
create accounts, change roles or modify PostgreSQL. The final P0 report records
test outcomes; do not infer that a shared API exists from a publishable repository.

## Preservation and structure

Before preparation, working files (including private ignored local inputs),
indexed versions, binary patches, the Git index and a history bundle were saved
in an access-restricted directory outside Git:
`C:/Users/PowerUser/Documents/Retail-Collaboration-P0/run_20261108_01`.
Virtual environments were not copied and remain untouched locally. Keep this
private preservation directory private; it includes the local environment file.

Current source is organized under backend/ and database/. The redundant nested
tree contained only an empty schema.sql and was moved into that preservation
directory rather than deleted. No valid application/importer source was removed.
The frontend workspace contains onboarding only; no runnable UI was invented.

Staging must use the latest working versions, not just the earlier staged rename
contents. Newly prepared code/tests and documents are explicitly included in the
reviewed candidate index. Generated reports, private review registers, caches and
the dataset are removed from the candidate Git tree, not deleted from private
preservation/local storage. Review `git diff --cached` before authorizing a commit.

## Sensitive information review

- Root .env is ignored and must remain untracked. .env.example and the commented
  frontend example contain no real credentials and do not create accounts.
- Ignore rules protect dumps (including plain SQL except the approved schema and
  future migration SQL), archives/datasets, private keys, encrypted credential
  files, local databases, reports, environments and build/cache outputs.
- A targeted scan checks current configured secrets against candidate source,
  index and available history without printing their values. Generic patterns
  are an additional heuristic, not proof that no unknown secret ever existed.
- Current credentials disclosed outside Git still need a separately approved
  rotation before remote exposure. Do not change them as part of P0.
- Dataset ZIP, generated reports and bytecode exist in older commits. A deletion
  in the candidate tree does not erase history. Dataset material is public UCI
  content with attribution; reports also include local operational information.
  Review visibility/retention before publication. Any history rewrite requires
  separate approval and teammate coordination; none is performed here.

The exact candidate file list is in [COMMIT_MANIFEST.md](COMMIT_MANIFEST.md).
Git's rename display may vary; inspect paths in the candidate tree, not only
similarity labels. No backups, datasets or private verification artifacts belong
in that manifest.

The isolated Neon test hostname and branch ID belong in the private target
file described in [Account security](ACCOUNT_SECURITY.md#isolated-neon-verification).
Keep the target, password file and runtime files in the Windows user profile.
Check the entire Git range intended for publication, since a later removal
from the working tree leaves the earlier blob reachable from its commit.

## Review checklist before commit/push approval

1. Inspect the candidate diff and file manifest; preserve the external snapshot.
2. Run offline tests, then the maintainer's full SELECT-only integration suite.
   Bootstrap write tests remain deliberately skipped.
3. Verify OpenAPI matches app.openapi(), internal documentation links resolve,
   examples are synthetic, and environment examples contain no secrets.
4. Verify current runtime/database/auth source and .env/schema bytes were not
   changed by P0; verify PostgreSQL counts, fingerprints and sequences remain
   unchanged after integration tests.
5. Review scan results, historical artifacts, repository visibility, collaborator
   permissions and whether an application code license should be selected.
6. Approve an explicit commit and push separately. Until then, remote main still
   contains the older layout and teammates should not assume this setup is live.

## Remaining functional blockers (not Git publication blockers)

- Shared HTTPS development API and development database copy are not provisioned.
- Runtime intentionally accepts localhost only. Deployment needs a reviewed
  environment, trusted-host/proxy, origin, Secure-cookie and session design.
- No application users exist; bootstrap and individual teammate provisioning need
  separate approval. Runtime SELECT-only access must not be weakened.
- React/Vite frontend is implemented. Review its lockfile, demo/live separation and
  synthetic tests; live authenticated integration remains unverified.
- CI/branch protection and a team API/schema review policy need setup/approval.
- A populated cloud development copy needs an approved post-import backup/copy;
  the original verified backup predates invoice import. Do not re-import production.

Backend can start fixture-based work immediately after publication. Frontend can
start contract-based design/mocks; real login and shared data access require the
later hosting/account phase. Neither teammate needs PostgreSQL locally.

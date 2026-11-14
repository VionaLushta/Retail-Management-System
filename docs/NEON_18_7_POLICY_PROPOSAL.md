# PostgreSQL 18.7 policy proposal — INACTIVE

Compatibility remains UNVERIFIED. This document and the pure predicate in
`tools/neon_version_policy_proposal.py` do not authorize integration testing,
provisioning, or activation. No production entry point imports the proposal.

The active coordinator continues to require exactly `180006`. The proposed
explicit allowlist is `{'180006', '180007'}`. Other minor versions and other major
versions remain rejected; there is no range comparison, normalization, environment
override, command-line switch, or automatic promotion of the proposal.

## Outstanding integration verification (requires separate authorization)

- On PostgreSQL 18.7, validate all catalog queries and their result shapes, role
  inventories, ownership, membership options, database/schema/table/column ACLs,
  sequence access, grant options, triggers, rules, RLS, identity/defaults and keys.
- Verify exported/imported REPEATABLE READ, READ ONLY snapshots across the parent
  and fingerprint worker, including closure, cancellation and timeout behavior.
  Preserve the 900-second worker deadline and existing parent/cleanup bounds.
- Verify all eight historical canonical fingerprints and both digest algorithms.
  Check `row_to_json` output, numeric and timestamp representations, time-zone
  settings and relevant time-zone-data changes. Repeat final comparisons with
  account reconciliation handling the expected users-table change. Never update
  reference fingerprints just to suppress a mismatch.
- Verify runtime SELECT-only permissions and bootstrap column-scoped INSERT
  permissions, including JSON cast-function EXECUTE checks. Any insert/identity
  permission experiment belongs in a separately approved disposable database;
  ordinary read-only integration approval does not authorize writes or role work.
- Verify the restricted SERIALIZABLE transaction, GENERATED ALWAYS identity
  without extra sequence grants, Argon2id verification, commit-uncertainty handling
  and role retirement in a separately approved isolated integration environment.
- Review the official 18.7 index-corruption/reindex cautions against actual index
  types and history, including GIN, unconstrained bpchar, GiST trigram and TOAST
  indexes. The checked-in B-tree/character(3) schema is not proof of live health.
- Review incremental-backup cautions and recovery evidence with the database
  operator/provider. Do not assume Neon backups use upstream incremental-backup
  tooling. This proposal authorizes no REINDEX, backup or repair operation.

Official references: [18.7 release notes](https://www.postgresql.org/docs/release/18.7/)
and [versioning policy](https://www.postgresql.org/support/versioning/).

## Activation control

1. Preserve sanitized integration evidence, resolve every failed check, and obtain
   separate explicit owner approval for activating this exact two-version policy.
2. In a subsequent reviewed source change, wire the approved predicate to the
   coordinator's existing `PREFLIGHT_SERVER_VERSION_REJECTED` check. Read
   `current_setting('server_version_num')` as a string and apply exact allowlist
   membership. Preserve its diagnostic stage and fail-closed behavior.
3. Include the policy module in the coordinator's protected source-hash inventory,
   update the active-policy regression expectation, and rerun offline verification.
   Preserve the endpoint/CA pins, TLS verify-full, database/session identity,
   catalog/privilege checks, fingerprints, transaction limits, cleanup, named
   confirmation and no-automatic-retry behavior without exception.
4. Activation approval does not authorize a live diagnostic or provisioning run.
   Each live operation still needs its own explicit authorization.

Keeping 18.6 in this proposal is compatibility scope, not a recommendation to
downgrade or defer security updates. It does not certify either version's current
installation, data integrity or operational safety.

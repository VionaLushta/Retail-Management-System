# Migration 018 payment reconciliation procedure

Run the review on a disposable restored copy first. This is a read-only preflight and a handoff for a reviewed data migration. There is no blanket SQL to clear the completed-status guard. An authorized DBA and a finance reviewer must approve the mapping and any subsequent production changes.

## 1. Identify the profile and freeze a recovery point

Record the applied migration checksums, database version, owner, runtime roles and current application commit. Inspect the database objects below. A `sync_store_invoice` trigger or `collect_store_payment` function indicates the PR #2 path. An `issue_invoice_after_order_confirmation` trigger indicates the alternate invoice branch. Verify actual catalog objects even when deployment records name a known branch.

```sql
BEGIN READ ONLY;
SELECT current_database(), current_setting('server_version');

SELECT t.tgname, p.proname, t.tgenabled
FROM pg_trigger t
JOIN pg_proc p ON p.oid = t.tgfoid
WHERE t.tgrelid = to_regclass('public.customer_orders')
  AND NOT t.tgisinternal
ORDER BY t.tgname;

SELECT p.oid::regprocedure AS function_name,
       pg_get_userbyid(p.proowner) AS owner,
       p.prosecdef,
       has_function_privilege(to_regrole('retail_account_writer'), p.oid, 'EXECUTE') AS writer_can_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public' AND p.proname IN
  ('collect_store_payment','issue_store_invoice','sync_store_invoice',
   'issue_invoice_on_confirmation','issue_operational_invoice','post_operational_payment');
COMMIT;
```

Before production reconciliation, authorize a write freeze for checkout, payment, delivery/returns and legacy integrations. Run the protected backup, verify its checksum, and restore it to a separate target. Archive the object inventory and encrypted evidence extracts.

## 2. Inventory existing evidence

Use the immutable order link where the legacy profile has it. Compare it with the invoice number pattern and stop on a disagreement. The optional fields below are read through JSON projections so that this review also works on the main profile. This query intentionally excludes imported historical invoice records.

```sql
BEGIN READ ONLY;
WITH candidates AS (
    SELECT i.invoice_id, i.invoice_no, i.invoice_date,
           to_jsonb(i)->>'order_id' AS linked_order,
           to_jsonb(i)->>'currency' AS invoice_currency,
           to_jsonb(i)->>'payment_status' AS invoice_status,
           to_jsonb(i)->>'collected_by' AS recorded_actor
    FROM public.invoices i
    WHERE to_jsonb(i)->>'order_id' IS NOT NULL
       OR i.invoice_no LIKE 'WEB-%'
       OR i.invoice_no LIKE 'RMS-ORDER-%'
)
SELECT i.*, o.order_id, o.status AS order_status, o.total AS order_total,
       to_jsonb(o)->>'currency' AS order_currency, o.payment_method AS order_method,
       p.payment_id, p.amount, p.paid_at,
       to_jsonb(p)->>'payment_status' AS legacy_event_status,
       to_jsonb(p)->>'payment_method' AS legacy_event_method
FROM candidates i
LEFT JOIN public.customer_orders o ON o.order_id::text =
    coalesce(i.linked_order, substring(i.invoice_no FROM '^(?:WEB-|RMS-ORDER-)([0-9]+)$'))
LEFT JOIN public.payments p ON p.invoice_id = i.invoice_id
ORDER BY i.invoice_id, p.payment_id;
COMMIT;
```

Reconcile each row against invoice lines, order currency and settlement evidence. Use terminal receipts for card and courier handover records for cash. Check references, timestamps, actor, refunds, order state and amount. Classify each row as unpaid, settled, partially settled, refunded, void or disputed. Stop on orphan references, duplicate receipts, conflicting currencies, a completed status with missing proof, or evidence attached to an order still marked unpaid. Delivery alone cannot establish settlement. Preserve the legacy date and invoice number for matched records. Leave imported historical invoices and payments intact.

## 3. Prepare and rehearse the cutover

- Have finance sign an evidence register keyed on original invoice ID and payment ID. Record source reference, verified amount/currency, actual settlement timestamp, legacy actor when supported, and importing administrator. Store signed evidence and hashes off-repository. Assign a deterministic event UUID per verified source record to make reruns safe.
- Have the DBA prepare a versioned, transactional bridge migration reviewed against this profile. In the same maintenance window, it must retire legacy payment execution and competing triggers, validate every supported legacy invoice link, and write only evidenced opening events to the protected ledger. The original 018 at 438ba4e aborted on completed `WEB-*` invoices. The revised migration accepts the owner-loaded evidence table described in the [cutover runbook](PRODUCTION_BLOCKER_RESOLUTION.md), with the updated checksum manifest. Do not clear legacy statuses or simulate new settlements to pass it.
- If an event lacks mandatory provenance or has a historical timestamp or actor the current ledger cannot represent faithfully, stop and escalate. The normal posting API stamps the current time and actor and enforces delivered state. It is not an import mechanism.
- Exercise rollback and replay on the restored copy with unpaid, paid, cancelled and disputed cases. Test duplicate source records, wrong-currency and mismatched-total conditions, simultaneous API posts, and old/new privileges. Verify the bridge aborts without partial writes on an unmatched row. Verify a second run adds no rows.

## 4. Acceptance and rollback

Finance and the DBA separately compare pre-cutover and post-cutover invoice counts and identifiers, plus paid, refunded, net and outstanding amounts **by currency and order**. Compare source event counts, dates and evidence IDs. Check the expected writer can call the new function, the old writer path is unusable, and neither runtime role can update/delete ledger rows directly. Re-run supervised invoice/PDF access, courier handover, returns, and live vs. historical reporting. Reopen writes only after owners sign off.

If validation fails, keep checkout and ledger writes frozen. Preserve the evidence snapshots and any new events. Restore into a separate recovery target or return to the pre-cutover application only after reconciling grants and any transactions accepted after the recovery point. Never destroy or overwrite historical invoices to make a rollback pass.

## Revised 018 kit

Use the [production blocker resolution](PRODUCTION_BLOCKER_RESOLUTION.md) for the governed evidence table, known trigger retirement, and isolated rehearsal. This document's preflight queries remain useful for identifying the installed profile and reviewing the original source records.

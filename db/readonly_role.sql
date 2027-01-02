-- What the agent's login may do: read the five company tables and the policy passages, and
-- nothing else. It cannot even read the run log.
-- Run by scripts/create_readonly_role.py, and again by scripts/load_db.py, because
-- replacing a table also removes the permissions on it.
--
-- The protection is the missing write permission. The read-only default below is only a
-- second layer, because any session can switch it off for itself.
ALTER ROLE invoice_reader SET default_transaction_read_only = on;

GRANT USAGE ON SCHEMA public TO invoice_reader;
GRANT SELECT ON vendors, purchase_orders, po_lines, goods_receipts, past_invoices,
    policy_chunks
    TO invoice_reader;

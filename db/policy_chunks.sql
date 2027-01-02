-- The policy passages and their embeddings. Filled by scripts/embed_policies.py.
-- There is no vector index: with about 20 passages, comparing with all of them is exact and fast.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS policy_chunks (
    chunk_id  text PRIMARY KEY,
    policy_id text NOT NULL,
    -- The vendor whose contract this is, or NULL for a general rule. It is not a foreign key,
    -- because load_db.py replaces the vendors table.
    vendor_id text,
    content   text NOT NULL,
    model     text NOT NULL,  -- vectors from two models cannot be compared
    embedding vector(384) NOT NULL
);

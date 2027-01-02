-- Every agent run, step by step. Written with the login that can write, never by the agent.
CREATE TABLE IF NOT EXISTS agent_runs (
    run_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    label         text NOT NULL,       -- which set of runs it belongs to, such as pilot-1
    invoice_ref   text NOT NULL,       -- which invoice, such as dev-01
    settings      jsonb NOT NULL,      -- provider, model, prompt and where the invoice came from
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,         -- NULL: still running, or stopped halfway
    decision      text CHECK (decision IN ('APPROVE', 'HOLD')),
    issue_codes   text[],
    policy_ids    text[],
    explanation   text,
    forced_reason text                 -- set when our code imposed the HOLD, not the agent
);

CREATE TABLE IF NOT EXISTS agent_steps (
    run_id        bigint NOT NULL REFERENCES agent_runs,
    position      integer NOT NULL,    -- the order of the rows in one run
    step          integer NOT NULL,    -- the model request that this row belongs to
    kind          text NOT NULL CHECK (kind IN ('model', 'tool')),
    tool          text,
    input         json,                -- json and not jsonb, which would reorder the keys
    output        json,
    error         text,
    input_tokens  integer,
    cached_tokens integer,
    output_tokens integer,
    seconds       double precision NOT NULL,
    PRIMARY KEY (run_id, position)
);

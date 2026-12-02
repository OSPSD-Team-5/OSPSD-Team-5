CREATE TABLE kickoff_agent_progress (
    run_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES kickoff_accounts(id) ON DELETE CASCADE,
    turn_id TEXT,
    status TEXT NOT NULL CHECK (status IN (
        'working', 'awaiting_input', 'awaiting_approval', 'interrupted', 'cancelled'
    )),
    lease_until BIGINT,
    result_json TEXT
);
CREATE INDEX kickoff_agent_progress_owner ON kickoff_agent_progress(owner_id);

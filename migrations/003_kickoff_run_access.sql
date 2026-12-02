CREATE TABLE kickoff_run_access (
    run_id TEXT PRIMARY KEY,
    session_hash TEXT NOT NULL REFERENCES kickoff_sessions(session_hash) ON DELETE CASCADE
);
CREATE INDEX kickoff_run_session ON kickoff_run_access(session_hash);
CREATE TABLE kickoff_run_tokens (
    token_hash TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES kickoff_run_access(run_id) ON DELETE CASCADE,
    operation TEXT NOT NULL,
    expires_at BIGINT NOT NULL
);
CREATE INDEX kickoff_token_expiry ON kickoff_run_tokens(expires_at);
CREATE INDEX kickoff_token_run ON kickoff_run_tokens(run_id);

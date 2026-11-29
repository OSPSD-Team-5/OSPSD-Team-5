CREATE TABLE kickoff_connections (
    user_id TEXT NOT NULL REFERENCES kickoff_accounts(id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (provider IN ('calendar','dropbox','trello')),
    status TEXT NOT NULL CHECK (status IN ('connected','reconnect_required','disconnected')),
    account_id TEXT, account_label TEXT, consent_expires_at BIGINT, sealed_grant TEXT,
    PRIMARY KEY (user_id, provider)
);

CREATE TABLE kickoff_connection_attempts (
    user_id TEXT NOT NULL REFERENCES kickoff_accounts(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    session_hash TEXT NOT NULL REFERENCES kickoff_sessions(session_hash) ON DELETE CASCADE,
    state_hash TEXT NOT NULL, sealed_attempt TEXT NOT NULL, expires_at BIGINT NOT NULL,
    PRIMARY KEY (user_id, provider)
);
CREATE INDEX kickoff_connection_attempt_session ON kickoff_connection_attempts(session_hash);

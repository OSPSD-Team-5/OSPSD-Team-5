CREATE TABLE kickoff_accounts (
    id TEXT PRIMARY KEY,
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    UNIQUE (issuer, subject)
);

CREATE TABLE kickoff_login_attempts (
    browser_hash TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    nonce TEXT NOT NULL,
    verifier TEXT NOT NULL,
    expires_at BIGINT NOT NULL
);
CREATE INDEX kickoff_attempt_expiry ON kickoff_login_attempts (expires_at);

CREATE TABLE kickoff_sessions (
    session_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES kickoff_accounts (id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    expires_at BIGINT NOT NULL
);
CREATE INDEX kickoff_sessions_user ON kickoff_sessions (user_id);
CREATE INDEX kickoff_session_expiry ON kickoff_sessions (expires_at);

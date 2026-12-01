ALTER TABLE kickoff_accounts ADD COLUMN deletion_requested_at BIGINT;
ALTER TABLE kickoff_sessions ADD COLUMN authenticated_at BIGINT NOT NULL DEFAULT 0;

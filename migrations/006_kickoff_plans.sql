-- Track 2: saved plans, their revisions and approvals, and one execution per plan.
-- Rows belong to the account, not to a run or session, so drafts survive logout.
-- Removing the account row (operator, after reconciliation) removes all of them.
CREATE TABLE kickoff_plans (
    plan_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES kickoff_accounts (id) ON DELETE CASCADE,
    origin_run_id TEXT NOT NULL,
    -- The Agent turn that drafted the plan; a retried create returns the same plan.
    origin_turn_id TEXT NOT NULL,
    current_revision INTEGER NOT NULL,
    -- Set once, atomically, when an approved revision is claimed for publishing.
    published_revision INTEGER,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    UNIQUE (user_id, origin_run_id, origin_turn_id)
);
CREATE INDEX kickoff_plans_user ON kickoff_plans (user_id, updated_at);

CREATE TABLE kickoff_plan_revisions (
    plan_id TEXT NOT NULL REFERENCES kickoff_plans (plan_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    author TEXT NOT NULL CHECK (author IN ('agent', 'user')),
    body TEXT NOT NULL,
    digest TEXT NOT NULL,
    created_at BIGINT NOT NULL,
    approved_at BIGINT,
    -- Session hash of the approving browser; only runs of that session may publish.
    approved_session TEXT,
    PRIMARY KEY (plan_id, revision)
);

CREATE TABLE kickoff_plan_executions (
    plan_id TEXT PRIMARY KEY REFERENCES kickoff_plans (plan_id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    run_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    result TEXT NOT NULL,
    claimed_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    FOREIGN KEY (plan_id, revision) REFERENCES kickoff_plan_revisions (plan_id, revision)
);

CREATE TABLE kickoff_rate_limits (
    bucket TEXT NOT NULL,
    actor TEXT NOT NULL,
    resets_at BIGINT NOT NULL,
    hits INTEGER NOT NULL,
    PRIMARY KEY (bucket, actor)
);
CREATE INDEX kickoff_rate_expiry ON kickoff_rate_limits(resets_at);

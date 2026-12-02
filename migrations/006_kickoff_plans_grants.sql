GRANT SELECT, INSERT ON kickoff_plans TO kickoff_runtime;
GRANT UPDATE (current_revision, published_revision, updated_at) ON kickoff_plans TO kickoff_runtime;
GRANT SELECT, INSERT ON kickoff_plan_revisions TO kickoff_runtime;
GRANT UPDATE (approved_at, approved_session) ON kickoff_plan_revisions TO kickoff_runtime;
GRANT SELECT, INSERT ON kickoff_plan_executions TO kickoff_runtime;
GRANT UPDATE (status, result, updated_at) ON kickoff_plan_executions TO kickoff_runtime;

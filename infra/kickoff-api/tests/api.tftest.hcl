mock_provider "google" {}

variables {
  project_id    = "ospsd-team5"
  public_origin = "https://kickoff-test.web.app"
  secret_versions = {
    DATABASE_URL                  = 1
    KICKOFF_GRANT_KEY             = 1
    KICKOFF_GOOGLE_CLIENT_ID      = 1
    KICKOFF_GOOGLE_CLIENT_SECRET  = 1
    KICKOFF_DROPBOX_CLIENT_ID     = 1
    KICKOFF_DROPBOX_CLIENT_SECRET = 1
    KICKOFF_TRELLO_CLIENT_ID      = 1
    KICKOFF_TRELLO_CLIENT_SECRET  = 1
  }
}

run "foundations_do_not_deploy_an_api" {
  command = plan
  assert {
    condition     = length(google_cloud_run_v2_service.api) == 0 && length(google_secret_manager_secret.runtime) == 8
    error_message = "Default creates only scoped foundations; never an incomplete service."
  }
  assert {
    condition     = !contains(keys(google_secret_manager_secret.runtime), "DATABASE_MIGRATION_URL")
    error_message = "Runtime must never receive a migration-owner secret."
  }
  assert {
    condition     = google_artifact_registry_repository_iam_member.build_api.role == "roles/artifactregistry.writer" && google_artifact_registry_repository_iam_member.build_agent.repository == "team5-kickoff-agent-verify" && google_project_iam_member.build_logs.role == "roles/logging.logWriter"
    error_message = "The separate builder needs only the two image repositories and log writing, not Run or runtime secrets."
  }
  assert {
    condition     = strcontains(google_logging_project_exclusion.oauth_callbacks.filter, "team5-kickoff-api-verify") && strcontains(google_logging_project_exclusion.oauth_callbacks.filter, "/callback")
    error_message = "The callback log exclusion must target this M2 API only."
  }
}

run "reviewed_api_stays_private_by_default" {
  command = plan
  variables {
    application_ready = true
    release           = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" }
  }
  assert {
    condition     = !google_cloud_run_v2_service.api[0].invoker_iam_disabled && google_cloud_run_v2_service.api[0].ingress == "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
    error_message = "Private bootstrap must not allow unauthenticated browser traffic."
  }
  assert {
    condition     = google_cloud_run_v2_service.api[0].scaling[0].max_instance_count == 1 && google_cloud_run_v2_service.api[0].template[0].max_instance_request_concurrency == 4
    error_message = "Keep the initial API request budget bounded."
  }
  assert {
    condition     = [for e in google_cloud_run_v2_service.api[0].template[0].containers[0].env : e.value if e.name == "CALENDAR_MODE"] == ["kickoff"]
    error_message = "M2 must not fall back to shared-account hosted/local mode."
  }
  assert {
    condition     = length([for e in google_cloud_run_v2_service.api[0].template[0].containers[0].env : e if length(e.value_source) > 0]) == 8
    error_message = "All runtime credentials must be secret references."
  }
}

run "browser_access_requires_explicit_review" {
  command = plan
  variables {
    application_ready       = true
    browser_access_reviewed = true
    agent                   = { subject = "123456789012345678901", audience = "https://api-example.run.app" }
    release                 = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" }
  }
  assert {
    condition     = google_cloud_run_v2_service.api[0].invoker_iam_disabled && google_cloud_run_v2_service.api[0].ingress == "INGRESS_TRAFFIC_ALL"
    error_message = "Firebase needs a reachable service; app auth and Agent identity still enforce access."
  }
  assert {
    condition     = [for e in google_cloud_run_v2_service.api[0].template[0].containers[0].env : e.value if e.name == "KICKOFF_AGENT_SUBJECT"] == ["123456789012345678901"]
    error_message = "Bind internal access to the exact Agent service account subject."
  }
}

run "reject_incomplete_runtime_configuration" {
  command = plan
  variables {
    application_ready = true
    secret_versions   = {}
    release           = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" }
  }
  expect_failures = [google_cloud_run_v2_service.api]
}

run "reject_migration_secret_on_runtime" {
  command = plan
  variables {
    secret_versions = { DATABASE_MIGRATION_URL = 1 }
  }
  expect_failures = [var.secret_versions]
}

run "reject_unguarded_public_service" {
  command = plan
  variables {
    browser_access_reviewed = true
  }
  expect_failures = [var.browser_access_reviewed]
}

run "reject_mutable_secret_versions" {
  command = plan
  variables {
    secret_versions = { DATABASE_URL = 0 }
  }
  expect_failures = [var.secret_versions]
}

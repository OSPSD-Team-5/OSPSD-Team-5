mock_provider "google" {}

variables {
  project_id = "ospsd-team5"
}

run "foundations_do_not_deploy_missing_application" {
  command = plan
  assert {
    condition     = length(google_cloud_run_v2_service.agent) == 0 && length(google_cloud_run_v2_service_iam_member.api_invoker) == 0 && length(google_secret_manager_secret_iam_member.model_key) == 0
    error_message = "The default plan must not deploy a placeholder, grant API access or need a model secret."
  }
}

run "scripted_agent_is_bounded_and_private" {
  command = plan
  variables {
    release           = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" }
    application_ready = true
    api               = { service_name = "kickoff-api-verify", service_url = "https://kickoff-api-example.run.app", audience = "https://kickoff-api-example.run.app" }
  }
  assert {
    condition     = google_cloud_run_v2_service.agent[0].invoker_iam_disabled == false && google_cloud_run_v2_service.agent[0].ingress == "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
    error_message = "This foundation cannot expose an unauthenticated direct browser endpoint."
  }
  assert {
    condition     = google_cloud_run_v2_service.agent[0].scaling[0].max_instance_count == 1 && google_cloud_run_v2_service.agent[0].template[0].max_instance_request_concurrency == 2 && google_cloud_run_v2_service.agent[0].template[0].timeout == "55s"
    error_message = "Initial concurrency and request time must be bounded."
  }
  assert {
    condition = { for env in google_cloud_run_v2_service.agent[0].template[0].containers[0].env : env.name => env.value } == {
      KICKOFF_AGENT_EXECUTION_PAUSED = "false"
      KICKOFF_MODEL_BACKEND          = "scripted"
      KICKOFF_API_BASE_URL           = "https://kickoff-api-example.run.app"
      KICKOFF_API_AUDIENCE           = "https://kickoff-api-example.run.app"
      KICKOFF_RELEASE                = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
    error_message = "Agent settings must contain no DB, provider grant, service-account key or model key in scripted mode."
  }
  assert {
    condition     = google_cloud_run_v2_service.agent[0].template[0].containers[0].startup_probe[0].http_get[0].path == "/ready" && google_cloud_run_v2_service.agent[0].template[0].containers[0].liveness_probe[0].http_get[0].path == "/health"
    error_message = "Health paths must match the agreed agent contract."
  }
  assert {
    condition     = google_cloud_run_v2_service_iam_member.api_invoker[0].name == "kickoff-api-verify" && google_cloud_run_v2_service_iam_member.api_invoker[0].role == "roles/run.invoker"
    error_message = "Agent invocation authority must be scoped to one API."
  }
}

run "reject_unreviewed_application" {
  command = plan
  variables {
    release = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" }
  }
  expect_failures = [google_cloud_run_v2_service.agent]
}

run "browser_access_is_explicit" {
  command = plan
  variables {
    application_ready       = true
    browser_access_reviewed = true
    execution_paused        = true
    api                     = { service_name = "kickoff-api-verify", service_url = "https://kickoff-api-example.run.app", audience = "https://kickoff-api-example.run.app" }
    release                 = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" }
  }
  assert {
    condition     = google_cloud_run_v2_service.agent[0].invoker_iam_disabled && google_cloud_run_v2_service.agent[0].ingress == "INGRESS_TRAFFIC_ALL"
    error_message = "Only reviewed browser mode may bypass platform invocation IAM. Application auth remains required."
  }
  assert {
    condition     = one([for env in google_cloud_run_v2_service.agent[0].template[0].containers[0].env : env.value if env.name == "KICKOFF_AGENT_EXECUTION_PAUSED"]) == "true"
    error_message = "The operator pause must reach the Agent service."
  }
}

run "reject_unreviewed_browser_access" {
  command = plan
  variables {
    browser_access_reviewed = true
  }
  expect_failures = [var.browser_access_reviewed]
}

run "reject_release_without_api_contract" {
  command = plan
  variables {
    application_ready = true
    release           = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" }
  }
  expect_failures = [google_cloud_run_v2_service.agent]
}

run "reject_mutable_image_reference" {
  command = plan
  variables {
    application_ready = true
    api               = { service_name = "kickoff-api-verify", service_url = "https://kickoff-api-example.run.app", audience = "https://kickoff-api-example.run.app" }
    release           = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "latest" }
  }
  expect_failures = [var.release]
}

run "real_model_key_is_a_pinned_reference_only" {
  command = plan
  variables {
    application_ready = true
    api               = { service_name = "kickoff-api-verify", service_url = "https://kickoff-api-example.run.app", audience = "https://kickoff-api-example.run.app" }
    release           = { commit = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", digest = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" }
    model             = { backend = "provider_selected_by_track4", name = "approved-model", api_key = { secret_id = "kickoff-model", version = 2 } }
  }
  assert {
    condition     = google_secret_manager_secret_iam_member.model_key[0].secret_id == "kickoff-model" && google_secret_manager_secret_iam_member.model_key[0].role == "roles/secretmanager.secretAccessor"
    error_message = "Only the configured model secret may be readable by the agent."
  }
  assert {
    condition = [for env in google_cloud_run_v2_service.agent[0].template[0].containers[0].env :
      env.value_source[0].secret_key_ref[0].version if env.name == "KICKOFF_MODEL_API_KEY"
    ] == ["2"]
    error_message = "Model credentials must use a numeric secret version, never plaintext or latest."
  }
}

run "reject_unpinned_model_secret" {
  command = plan
  variables {
    model = { backend = "provider_selected_by_track4", name = "approved-model", api_key = { secret_id = "kickoff-model", version = 0 } }
  }
  expect_failures = [var.model]
}

run "reject_scripted_model_secret" {
  command = plan
  variables {
    model = { api_key = { secret_id = "kickoff-model", version = 2 } }
  }
  expect_failures = [var.model]
}

run "reject_wrong_api_audience" {
  command = plan
  variables {
    api = { service_name = "kickoff-api-verify", service_url = "https://kickoff-api-example.run.app", audience = "https://other-service.run.app" }
  }
  expect_failures = [var.api]
}

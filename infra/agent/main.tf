locals {
  region = "us-central1"
  name   = "team5-kickoff-agent-${var.environment}"
  settings = merge(
    {
      KICKOFF_MODEL_BACKEND          = var.model.backend
      KICKOFF_AGENT_EXECUTION_PAUSED = tostring(var.execution_paused)
    },
    var.model.name == null ? {} : { KICKOFF_MODEL_NAME = var.model.name },
    var.api == null ? {} : {
      KICKOFF_API_BASE_URL = var.api.service_url
      KICKOFF_API_AUDIENCE = var.api.audience
    },
    var.release == null ? {} : { KICKOFF_RELEASE = var.release.commit },
  )
}

resource "google_artifact_registry_repository" "agent" {
  location      = local.region
  repository_id = local.name
  format        = "DOCKER"
}

resource "google_service_account" "agent" {
  account_id   = "team5-agent-${var.environment}"
  display_name = "Kickoff agent (${var.environment}) runtime"
}

# Scoped to one existing API. No project-wide Run, DB or credential-access roles.
resource "google_cloud_run_v2_service_iam_member" "api_invoker" {
  count    = var.api == null ? 0 : 1
  project  = var.project_id
  location = local.region
  name     = var.api.service_name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.agent.email}"
}

resource "google_secret_manager_secret_iam_member" "model_key" {
  count     = var.model.api_key == null ? 0 : 1
  project   = var.project_id
  secret_id = var.model.api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent.email}"
}

resource "google_cloud_run_v2_service" "agent" {
  count                = var.release == null ? 0 : 1
  name                 = local.name
  location             = local.region
  deletion_protection  = true
  ingress              = var.browser_access_reviewed ? "INGRESS_TRAFFIC_ALL" : "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  invoker_iam_disabled = var.browser_access_reviewed

  scaling {
    min_instance_count = 0
    max_instance_count = 1
  }
  template {
    service_account                  = google_service_account.agent.email
    max_instance_request_concurrency = 2
    timeout                          = "55s"
    containers {
      image = "${local.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.agent.repository_id}/agent@${var.release.digest}"
      ports {
        container_port = 8080
      }
      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }
      dynamic "env" {
        for_each = local.settings
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = var.model.api_key == null ? {} : { model_key = var.model.api_key }
        content {
          name = "KICKOFF_MODEL_API_KEY"
          value_source {
            secret_key_ref {
              secret  = env.value.secret_id
              version = tostring(env.value.version)
            }
          }
        }
      }
      startup_probe {
        http_get { path = "/ready" }
        period_seconds    = 5
        timeout_seconds   = 2
        failure_threshold = 12
      }
      liveness_probe {
        http_get { path = "/health" }
        period_seconds  = 30
        timeout_seconds = 2
      }
    }
  }
  lifecycle {
    precondition {
      condition     = var.application_ready && var.api != null
      error_message = "Deploy only a reviewed, working agent image with the M2 API identity/session contract configured."
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.model_key, google_cloud_run_v2_service_iam_member.api_invoker]
}

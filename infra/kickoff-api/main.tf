locals {
  region = "us-central1"
  name   = "team5-kickoff-api-${var.environment}"
  runtime_secrets = toset([
    "DATABASE_URL", "KICKOFF_GRANT_KEY",
    "KICKOFF_GOOGLE_CLIENT_ID", "KICKOFF_GOOGLE_CLIENT_SECRET",
    "KICKOFF_DROPBOX_CLIENT_ID", "KICKOFF_DROPBOX_CLIENT_SECRET",
    "KICKOFF_TRELLO_CLIENT_ID", "KICKOFF_TRELLO_CLIENT_SECRET",
  ])
  settings = merge({
    CALENDAR_MODE          = "kickoff"
    PYTHON_DOTENV_DISABLED = "1"
    }, var.public_origin == null ? {} : {
    KICKOFF_PUBLIC_ORIGIN       = var.public_origin
    KICKOFF_GOOGLE_REDIRECT_URI = "${var.public_origin}/api/auth/google/callback"
    }, var.agent == null ? {} : {
    KICKOFF_AGENT_SUBJECT  = var.agent.subject
    KICKOFF_AGENT_AUDIENCE = var.agent.audience
    }, var.release == null ? {} : {
    CALENDAR_RELEASE = var.release.commit
  })
}

resource "google_artifact_registry_repository" "api" {
  location      = local.region
  repository_id = local.name
  format        = "DOCKER"
}

resource "google_service_account" "api" {
  account_id   = "team5-api-${var.environment}"
  display_name = "Kickoff API (${var.environment}) runtime"
}

resource "google_service_account" "image_builder" {
  account_id   = "team5-build-${var.environment}"
  display_name = "Kickoff image builder (${var.environment}); no runtime secrets"
}

resource "google_artifact_registry_repository_iam_member" "build_api" {
  project    = var.project_id
  location   = local.region
  repository = google_artifact_registry_repository.api.repository_id
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.image_builder.email}"
}

# Agent foundations must be applied before these API/build foundations.
resource "google_artifact_registry_repository_iam_member" "build_agent" {
  project    = var.project_id
  location   = local.region
  repository = "team5-kickoff-agent-${var.environment}"
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.image_builder.email}"
}

resource "google_project_iam_member" "build_logs" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.image_builder.email}"
}

# Platform request URLs include OAuth callback queries even with access logs off.
resource "google_logging_project_exclusion" "oauth_callbacks" {
  name        = "${local.name}-oauth-callbacks"
  description = "Exclude this API's callback request URLs from the default log sink."
  filter      = <<-FILTER
    resource.type="cloud_run_revision"
    resource.labels.service_name="${local.name}"
    log_id("run.googleapis.com/requests")
    httpRequest.requestUrl=~"/api/(auth/google|connections/[^/?]+)/callback"
  FILTER
}

# Containers/references only. Never put secret contents in Terraform state.
resource "google_secret_manager_secret" "runtime" {
  for_each  = local.runtime_secrets
  secret_id = "${local.name}-${replace(lower(each.key), "_", "-")}"
  replication {
    auto {}
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_secret_manager_secret_iam_member" "runtime" {
  for_each  = google_secret_manager_secret.runtime
  secret_id = each.value.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.api.email}"
}

resource "google_cloud_run_v2_service" "api" {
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
    service_account                  = google_service_account.api.email
    max_instance_request_concurrency = 4
    timeout                          = "55s"
    containers {
      image = "${local.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.api.repository_id}/api@${var.release.digest}"
      ports { container_port = 8080 }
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
        for_each = var.secret_versions
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.runtime[env.key].secret_id
              version = tostring(env.value)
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
      condition = var.application_ready && var.public_origin != null && (
        toset(keys(var.secret_versions)) == local.runtime_secrets
      )
      error_message = "Review the real API image, canonical origin and all eight numeric runtime secret references before deployment."
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.runtime, google_logging_project_exclusion.oauth_callbacks]
}

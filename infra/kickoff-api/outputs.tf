output "service_url" {
  value = one(google_cloud_run_v2_service.api[*].uri)
}

output "runtime_service_account" {
  value = google_service_account.api.email
}

output "image_repository" {
  value = "${local.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.api.repository_id}/api"
}

output "image_builder_service_account" {
  value = google_service_account.image_builder.email
}

output "secret_ids" {
  value = { for name, secret in google_secret_manager_secret.runtime : name => secret.secret_id }
}

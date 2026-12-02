output "runtime_service_account" {
  value = google_service_account.agent.email
}

output "runtime_subject" {
  value = google_service_account.agent.unique_id
}

output "image_repository" {
  value = "${local.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.agent.repository_id}/agent"
}

output "service_url" {
  value = one(google_cloud_run_v2_service.agent[*].uri)
}

output "model_backend" {
  value = var.model.backend
}

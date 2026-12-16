output "cloud_run_service_url" {
  description = "URL of the deployed Cloud Run v2 service."
  value       = google_cloud_run_v2_service.app.uri
}

output "runtime_service_account_email" {
  description = "Least-privilege service account email attached to the service."
  value       = google_service_account.runtime.email
}

output "artifact_registry_repository" {
  description = "Artifact Registry repository ID for container builds."
  value       = google_artifact_registry_repository.app.id
}

output "secret_manager_secret_id" {
  description = "Secret Manager resource ID (populate the version value out-of-band)."
  value       = google_secret_manager_secret.gemini_api_key.id
}

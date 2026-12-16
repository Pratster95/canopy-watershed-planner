variable "project_id" {
  description = "Personal/sandbox Google Cloud project ID (never an internal or production project)."
  type        = string
}

variable "region" {
  description = "Google Cloud region for Cloud Run, Artifact Registry, and Secret Manager."
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Name prefix for the Cloud Run service and supporting resources."
  type        = string
  default     = "canopy-watershed-planner"
}

variable "container_image" {
  description = "Container image URI to deploy to Cloud Run (e.g., REGION-docker.pkg.dev/PROJECT/REPO/IMAGE:TAG)."
  type        = string
  default     = "us-central1-docker.pkg.dev/your-gcp-project-id/canopy-watershed-planner/app:latest"
}

variable "gemini_api_key_secret_name" {
  description = "Secret Manager secret ID holding the optional Gemini API key (value added out-of-band)."
  type        = string
  default     = "canopy-planner-gemini-api-key"
}

variable "use_vertex_ai" {
  description = "Set to true to call Gemini via Vertex AI in your personal project instead of an API key."
  type        = bool
  default     = true
}

variable "max_single_po_usd" {
  description = "Policy guardrail ceiling for a single synthetic purchase order."
  type        = number
  default     = 50000
}

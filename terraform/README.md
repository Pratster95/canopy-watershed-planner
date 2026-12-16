# Optional Infrastructure as Code (Terraform)

> **Important:** Deploying to Google Cloud is **optional**. You can run and test
> the entire agent locally using SQLite and an offline evaluation suite without
> any GCP project. If you choose to deploy with Terraform, use **only a personal
> or sandbox Google Cloud project** — never an internal, corporate, or
> production project, and never commit real `terraform.tfvars` or state files.

## Resources Provisioned
- Required APIs: Cloud Run, Artifact Registry, Secret Manager, Cloud Trace,
  Cloud Logging, Cloud DLP (Sensitive Data Protection), and Vertex AI.
- Least-privilege runtime service account (`canopy-planner-sa`) with scoped IAM roles.
- Artifact Registry Docker repository for the container image.
- Secret Manager secret container (`canopy-planner-gemini-api-key`) — secret
  *version values* are intentionally **not** stored in Terraform.
- Cloud Storage bucket for optional synthetic session/artifact backups (uniform
  bucket-level access, public access prevention enforced).
- Cloud Run v2 service configured with `APP_ENV=gcp`, `SECRETS_BACKEND=secret_manager`,
  `PII_REDACTION_BACKEND=cloud_dlp`, and `OTEL_EXPORTER=cloud_trace`.

## Usage
```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your personal/sandbox GCP project ID and container image.
terraform init -backend=false
terraform validate
# When ready to apply against your personal project:
# terraform init && terraform plan
```

variable "cluster_name" {
  type    = string
  default = "ledger"
}

variable "node_image" {
  description = "kind node image; default = kind v0.33.0's own default (pkg/apis/config/defaults/image.go)."
  type        = string
  default     = "kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5"
}

# Staged components, so the RAM gate (ram-gate.sh) can apply and measure one stage at a time.
variable "enable_argocd" {
  type    = bool
  default = false
}

variable "enable_monitoring" {
  type    = bool
  default = false
}

variable "enable_gitops" {
  description = "Create the repo credentials, the GHCR pull secret and the Ledger Argo CD Application. Needs enable_argocd and both token files."
  type        = bool
  default     = false
}

# Paths, never values. The files are read with file() only when enable_gitops is true.
variable "argocd_repo_token_path" {
  description = "Fine-grained PAT, this repo only, Contents read-only. Mode 600."
  type        = string
  default     = "~/.config/ledger/argocd-repo.token"
}

variable "ghcr_pull_token_path" {
  description = "Classic PAT with read:packages only. Mode 600."
  type        = string
  default     = "~/.config/ledger/ghcr-pull.token"
}

variable "github_user" {
  type    = string
  default = "hashithhh"
}

variable "repo_url" {
  type    = string
  default = "https://github.com/hashithhh/ledger.git"
}

# Chart versions checked against the repos' index.yaml on 2026-11-25.
variable "argocd_chart_version" {
  description = "argo/argo-cd 10.20.0 = Argo CD v3.6.3."
  type        = string
  default     = "10.20.0"
}

variable "argocd_apps_chart_version" {
  type    = string
  default = "2.0.10"
}

variable "prometheus_chart_version" {
  description = "prometheus-community/prometheus 30.0.1 = Prometheus v3.16.0 (server only; subcharts off)."
  type        = string
  default     = "30.0.1"
}

variable "grafana_chart_version" {
  description = "grafana-community/grafana 14.6.0 = Grafana 13.3.2 (the grafana/helm-charts repo marks its chart deprecated)."
  type        = string
  default     = "14.6.0"
}

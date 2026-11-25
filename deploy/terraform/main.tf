resource "kind_cluster" "ledger" {
  name           = var.cluster_name
  node_image     = var.node_image
  wait_for_ready = true

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"
    node {
      role = "control-plane"
    }
  }
}

resource "kubernetes_namespace_v1" "ns" {
  for_each = toset(["ledger", "argocd", "monitoring"])
  metadata {
    name = each.key
  }
}

# --- Ledger's secrets (the chart reads them through secrets.existingSecret; it generates none) ----
resource "random_password" "postgres" {
  length  = 32
  special = false # it is placed inside the DSN, so URL-safe characters only
}

resource "kubernetes_secret_v1" "ledger" {
  metadata {
    name      = "ledger-secrets"
    namespace = kubernetes_namespace_v1.ns["ledger"].metadata[0].name
  }
  data = {
    postgres-password = random_password.postgres.result
  }
}

# --- Argo CD ---------------------------------------------------------------------------------------
resource "helm_release" "argocd" {
  count      = var.enable_argocd ? 1 : 0
  name       = "argocd"
  namespace  = kubernetes_namespace_v1.ns["argocd"].metadata[0].name
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argo-cd"
  version    = var.argocd_chart_version
  timeout    = 600
  values     = [file("${path.module}/values/argocd.yaml")]
}

locals {
  repo_token = var.enable_gitops ? sensitive(trimspace(file(pathexpand(var.argocd_repo_token_path)))) : ""
  ghcr_token = var.enable_gitops ? sensitive(trimspace(file(pathexpand(var.ghcr_pull_token_path)))) : ""
  app        = yamldecode(file("${path.module}/../argocd/ledger-app.yaml"))
}

resource "kubernetes_secret_v1" "argocd_repo" {
  count = var.enable_gitops ? 1 : 0
  metadata {
    name      = "ledger-repo"
    namespace = kubernetes_namespace_v1.ns["argocd"].metadata[0].name
    labels    = { "argocd.argoproj.io/secret-type" = "repository" }
  }
  data = {
    type     = "git"
    url      = var.repo_url
    username = var.github_user
    password = local.repo_token
  }
  depends_on = [helm_release.argocd]
}

resource "kubernetes_secret_v1" "ghcr_pull" {
  count = var.enable_gitops ? 1 : 0
  metadata {
    name      = "ghcr-pull"
    namespace = kubernetes_namespace_v1.ns["ledger"].metadata[0].name
  }
  type = "kubernetes.io/dockerconfigjson"
  data = {
    ".dockerconfigjson" = jsonencode({
      auths = {
        "ghcr.io" = {
          username = var.github_user
          password = local.ghcr_token
          auth     = base64encode("${var.github_user}:${local.ghcr_token}")
        }
      }
    })
  }
}

# The Application, from deploy/argocd/ledger-app.yaml, through the argo/argocd-apps chart.
resource "helm_release" "ledger_app" {
  count      = var.enable_gitops ? 1 : 0
  name       = "ledger-app"
  namespace  = kubernetes_namespace_v1.ns["argocd"].metadata[0].name
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argocd-apps"
  version    = var.argocd_apps_chart_version
  values = [yamlencode({
    applications = {
      (local.app.metadata.name) = merge(local.app.spec, {
        namespace  = local.app.metadata.namespace
        finalizers = local.app.metadata.finalizers
      })
    }
  })]
  depends_on = [
    helm_release.argocd,
    kubernetes_secret_v1.argocd_repo,
    kubernetes_secret_v1.ghcr_pull,
    kubernetes_secret_v1.ledger,
  ]

  lifecycle {
    precondition {
      condition     = var.enable_argocd
      error_message = "enable_gitops needs enable_argocd = true."
    }
  }
}

# --- Monitoring (operational only: Prometheus server + Grafana, both small) ------------------------
resource "helm_release" "prometheus" {
  count      = var.enable_monitoring ? 1 : 0
  name       = "prometheus"
  namespace  = kubernetes_namespace_v1.ns["monitoring"].metadata[0].name
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "prometheus"
  version    = var.prometheus_chart_version
  timeout    = 600
  values     = [file("${path.module}/values/prometheus.yaml")]
}

resource "random_password" "grafana_admin" {
  count   = var.enable_monitoring ? 1 : 0
  length  = 24
  special = false
}

resource "kubernetes_secret_v1" "grafana_admin" {
  count = var.enable_monitoring ? 1 : 0
  metadata {
    name      = "grafana-admin"
    namespace = kubernetes_namespace_v1.ns["monitoring"].metadata[0].name
  }
  data = {
    admin-user     = "admin"
    admin-password = random_password.grafana_admin[0].result
  }
}

resource "helm_release" "grafana" {
  count      = var.enable_monitoring ? 1 : 0
  name       = "grafana"
  namespace  = kubernetes_namespace_v1.ns["monitoring"].metadata[0].name
  repository = "https://grafana-community.github.io/helm-charts"
  chart      = "grafana"
  version    = var.grafana_chart_version
  timeout    = 600
  values     = [file("${path.module}/values/grafana.yaml")]
  depends_on = [kubernetes_secret_v1.grafana_admin, helm_release.prometheus]
}

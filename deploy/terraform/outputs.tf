output "kube_context" {
  value = kind_cluster.ledger.context_name
}

output "grafana_admin_password" {
  description = "terraform output -raw grafana_admin_password"
  value       = var.enable_monitoring ? random_password.grafana_admin[0].result : null
  sensitive   = true
}

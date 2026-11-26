# Vault 4.18: the local environment, as code. Local machine only: no cloud provider block.
# Versions checked on registry.terraform.io on 2026-11-25 (latest at that date):
#   tehcyx/kind 0.13.0 (published 2026-10-22), hashicorp/kubernetes 3.5.0, hashicorp/helm 3.3.0,
#   hashicorp/random 3.9.1. Terraform CLI 1.17.2.
terraform {
  required_version = ">= 1.9.0"
  required_providers {
    kind = {
      source  = "tehcyx/kind"
      version = "0.13.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "3.5.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "3.3.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "3.9.1"
    }
  }
}

provider "kind" {}

# The cluster is created in the same configuration, so the providers read its credentials from the
# resource. Fine for a single local cluster; for anything shared, split the cluster into its own state.
provider "kubernetes" {
  host                   = kind_cluster.ledger.endpoint
  client_certificate     = kind_cluster.ledger.client_certificate
  client_key             = kind_cluster.ledger.client_key
  cluster_ca_certificate = kind_cluster.ledger.cluster_ca_certificate
}

provider "helm" {
  kubernetes = {
    host                   = kind_cluster.ledger.endpoint
    client_certificate     = kind_cluster.ledger.client_certificate
    client_key             = kind_cluster.ledger.client_key
    cluster_ca_certificate = kind_cluster.ledger.cluster_ca_certificate
  }
}

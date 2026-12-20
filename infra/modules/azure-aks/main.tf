# Forge AI · one AKS cluster with enterprise defaults at lab prices.
#   Entra ID sign-in + Azure RBAC, local accounts off, API server limited to known IPs
#   Workload Identity + OIDC issuer, Cilium overlay networking and network policy
#   Optional Istio add-on (canary releases, mTLS), optional Spot pool
#   Free tier control plane, Azure Linux nodes, automatic patching on Sundays
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = ">= 4.40.0, < 5.0.0" }
  }
}

variable "name" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "subnet_id" { type = string }
variable "zones" {
  description = "Availability zones for the nodes. Empty = no zone pinning (any capacity in the region). Not every subscription gets every zone for every VM size."
  type        = list(string)
  default     = []
}
variable "api_authorized_ip_ranges" { type = list(string) }
variable "cluster_admin_principal_ids" {
  description = "Principals (you, Argo CD's identity) that get 'AKS RBAC Cluster Admin'."
  type        = map(string)
  default     = {}
}
variable "system_vm_size" {
  type    = string
  default = "Standard_D4as_v5"
}
variable "system_node_count" {
  type    = number
  default = 1
}
variable "spot_pool" {
  description = "null = no Spot pool."
  type = object({
    vm_size   = string
    max_count = number
  })
  default = null
}
variable "istio_revision" {
  description = "null = no Istio. Newest: az aks mesh get-revisions -l <region> --query 'meshRevisions[0].revision' -o tsv"
  type        = string
  default     = null
}
variable "log_analytics_workspace_id" {
  type    = string
  default = null
}
variable "tags" { type = map(string) }

data "azurerm_client_config" "current" {}

resource "azurerm_user_assigned_identity" "cluster" {
  name                = "id-${var.name}-cluster"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_role_assignment" "cluster_network" {
  scope                = var.subnet_id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
}

resource "azurerm_kubernetes_cluster" "this" {
  name                = "aks-${var.name}"
  location            = var.location
  resource_group_name = var.resource_group_name
  dns_prefix          = "aks-${var.name}"
  node_resource_group = "rg-${var.name}-nodes"
  sku_tier            = "Free"
  tags                = var.tags

  api_server_access_profile {
    authorized_ip_ranges = var.api_authorized_ip_ranges
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }
  local_account_disabled = true
  azure_active_directory_role_based_access_control {
    azure_rbac_enabled = true
    tenant_id          = data.azurerm_client_config.current.tenant_id
  }
  oidc_issuer_enabled       = true
  workload_identity_enabled = true
  run_command_enabled       = true # pipelines use "az aks command invoke" (works from any runner IP)

  default_node_pool {
    name                        = "system"
    vm_size                     = var.system_vm_size
    vnet_subnet_id              = var.subnet_id
    zones                       = length(var.zones) > 0 ? var.zones : null
    node_count                  = var.system_node_count
    auto_scaling_enabled        = false
    os_sku                      = "AzureLinux"
    os_disk_type                = "Managed"
    os_disk_size_gb             = 64
    max_pods                    = 110
    temporary_name_for_rotation = "systemtmp"
    upgrade_settings { max_surge = "1" }
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
    outbound_type       = "loadBalancer" # no NAT gateway in the lab
    load_balancer_sku   = "standard"
    pod_cidr            = "192.168.0.0/16"
    service_cidr        = "172.16.0.0/16"
    dns_service_ip      = "172.16.0.10"
  }

  dynamic "service_mesh_profile" {
    for_each = var.istio_revision == null ? [] : [1]
    content {
      mode                             = "Istio"
      revisions                        = [var.istio_revision]
      external_ingress_gateway_enabled = true
      internal_ingress_gateway_enabled = false
    }
  }

  key_vault_secrets_provider {
    secret_rotation_enabled = true
  }

  dynamic "oms_agent" {
    for_each = var.log_analytics_workspace_id == null ? [] : [1]
    content {
      log_analytics_workspace_id      = var.log_analytics_workspace_id
      msi_auth_for_monitoring_enabled = true
    }
  }

  automatic_upgrade_channel = "patch"
  node_os_upgrade_channel   = "NodeImage"
  maintenance_window_auto_upgrade {
    frequency   = "Weekly"
    interval    = 1
    duration    = 4
    day_of_week = "Sunday"
    start_time  = "02:00"
    utc_offset  = "+05:30"
  }

  lifecycle { ignore_changes = [kubernetes_version] }
  depends_on = [azurerm_role_assignment.cluster_network]
}

resource "azurerm_kubernetes_cluster_node_pool" "spot" {
  count                 = var.spot_pool == null ? 0 : 1
  name                  = "spot"
  kubernetes_cluster_id = azurerm_kubernetes_cluster.this.id
  vm_size               = var.spot_pool.vm_size
  vnet_subnet_id        = var.subnet_id
  zones                 = length(var.zones) > 0 ? var.zones : null
  mode                  = "User"
  priority              = "Spot"
  eviction_policy       = "Delete"
  spot_max_price        = -1
  auto_scaling_enabled  = true
  min_count             = 0
  max_count             = var.spot_pool.max_count
  os_sku                = "AzureLinux"
  os_disk_type          = "Managed"
  os_disk_size_gb       = 64
  node_labels           = { "kubernetes.azure.com/scalesetpriority" = "spot" }
  node_taints           = ["kubernetes.azure.com/scalesetpriority=spot:NoSchedule"]
  tags                  = var.tags
  lifecycle { ignore_changes = [node_count] }
}

resource "azurerm_role_assignment" "admins" {
  for_each             = var.cluster_admin_principal_ids
  scope                = azurerm_kubernetes_cluster.this.id
  role_definition_name = "Azure Kubernetes Service RBAC Cluster Admin"
  principal_id         = each.value
}

data "azurerm_public_ip" "outbound" {
  name                = element(split("/", tolist(azurerm_kubernetes_cluster.this.network_profile[0].load_balancer_profile[0].effective_outbound_ips)[0]), 8)
  resource_group_name = azurerm_kubernetes_cluster.this.node_resource_group
}

output "id" { value = azurerm_kubernetes_cluster.this.id }
output "name" { value = azurerm_kubernetes_cluster.this.name }
output "fqdn" { value = azurerm_kubernetes_cluster.this.fqdn }
output "oidc_issuer_url" { value = azurerm_kubernetes_cluster.this.oidc_issuer_url }
output "kubelet_object_id" { value = azurerm_kubernetes_cluster.this.kubelet_identity[0].object_id }
output "outbound_ip" { value = data.azurerm_public_ip.outbound.ip_address }
output "node_resource_group" { value = azurerm_kubernetes_cluster.this.node_resource_group }
output "ca_certificate" {
  value     = azurerm_kubernetes_cluster.this.kube_config[0].cluster_ca_certificate
  sensitive = true
}

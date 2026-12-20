data "azurerm_client_config" "current" {}

data "terraform_remote_state" "base" {
  backend = "azurerm"
  config = {
    resource_group_name  = var.tf_state_resource_group
    storage_account_name = var.tf_state_storage_account
    container_name       = "tfstate"
    key                  = "base-azure.tfstate"
    use_azuread_auth     = true
  }
}

resource "random_string" "suffix" {
  length  = 5
  special = false
  upper   = false
}

locals {
  showcase = var.mode == "showcase"
  dr       = local.showcase && var.dr_enabled
  base     = data.terraform_remote_state.base.outputs
  me       = data.azurerm_client_config.current.object_id
  tags = {
    application = "forge"
    layer       = "stack"
    forge-env   = var.mode # `make down` sweeps anything left with this tag
    owner       = var.owner_email
    managed-by  = "terraform"
  }
  # In lab mode the platform cluster also runs the apps.
  apps_cluster = local.showcase ? one(module.aks_apps) : module.aks_platform
}

# ---------------- Resource groups ----------------
resource "azurerm_resource_group" "platform" {
  name     = "rg-forge-${var.mode}-platform"
  location = var.location
  tags     = local.tags
}

resource "azurerm_resource_group" "apps" {
  count    = local.showcase ? 1 : 0
  name     = "rg-forge-${var.mode}-apps"
  location = var.location
  tags     = local.tags
}

# Everything Crossplane creates goes here, so deleting this group is a guaranteed clean-up.
resource "azurerm_resource_group" "crossplane" {
  name     = "rg-forge-${var.mode}-crossplane"
  location = var.location
  tags     = merge(local.tags, { owner-tool = "crossplane" })
}

resource "azurerm_resource_group" "dr" {
  count    = local.dr ? 1 : 0
  name     = "rg-forge-${var.mode}-dr"
  location = var.dr_location
  tags     = local.tags
}

# ---------------- Logs (hard daily cap; off with AZ_MONITORING=false) ----------------
resource "azurerm_log_analytics_workspace" "this" {
  count               = var.monitoring_enabled ? 1 : 0
  name                = "log-forge-${var.mode}"
  location            = var.location
  resource_group_name = azurerm_resource_group.platform.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.5 # never more than ~$1.50/day of log ingestion
  tags                = local.tags
}

# ---------------- Networks ----------------
module "net_platform" {
  source              = "../../modules/azure-network"
  name                = "forge-${var.mode}-platform"
  location            = var.location
  resource_group_name = azurerm_resource_group.platform.name
  address_space       = "10.40.0.0/16"
  admin_ip            = var.admin_ip
  tags                = local.tags
}

module "net_apps" {
  count               = local.showcase ? 1 : 0
  source              = "../../modules/azure-network"
  name                = "forge-${var.mode}-apps"
  location            = var.location
  resource_group_name = azurerm_resource_group.apps[0].name
  address_space       = "10.41.0.0/16"
  admin_ip            = var.admin_ip
  tags                = local.tags
}

module "net_dr" {
  count               = local.dr ? 1 : 0
  source              = "../../modules/azure-network"
  name                = "forge-${var.mode}-dr"
  location            = var.dr_location
  resource_group_name = azurerm_resource_group.dr[0].name
  address_space       = "10.42.0.0/16"
  admin_ip            = var.admin_ip
  tags                = local.tags
}

locals {
  apps_net = local.showcase ? one(module.net_apps) : module.net_platform
  law_id   = one(azurerm_log_analytics_workspace.this[*].id) # null when monitoring is off
  # People who get cluster admin besides the pipeline (you, for kubectl / az aks command invoke)
  extra_admins = { for i, id in var.extra_cluster_admin_ids : "admin${i}" => id if id != "" }
  # Who may reach the cluster APIs: you, plus the GitHub runner of the current CI run (if any)
  api_ips = concat([var.admin_ip], [for ip in var.extra_api_ips : can(regex("/", ip)) ? ip : "${ip}/32"])
}

# Private DNS for PostgreSQL servers that Crossplane creates in the apps network.
resource "azurerm_private_dns_zone" "postgres" {
  name                = "forge-${var.mode}.private.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.crossplane.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  name                  = "link-apps"
  resource_group_name   = azurerm_resource_group.crossplane.name
  private_dns_zone_name = azurerm_private_dns_zone.postgres.name
  virtual_network_id    = local.apps_net.vnet_id
  tags                  = local.tags
}

# ---------------- Clusters ----------------
module "aks_platform" {
  source                      = "../../modules/azure-aks"
  name                        = "forge-${var.mode}-platform"
  location                    = var.location
  resource_group_name         = azurerm_resource_group.platform.name
  subnet_id                   = module.net_platform.aks_subnet_id
  api_authorized_ip_ranges    = local.api_ips
  cluster_admin_principal_ids = merge({ me = local.me }, local.extra_admins)
  system_vm_size              = var.platform_vm_size
  spot_pool                   = local.showcase || !var.lab_spot_pool ? null : { vm_size = var.spot_vm_size, max_count = 2 }
  istio_revision              = var.istio_revision
  zones                       = var.zones
  log_analytics_workspace_id  = local.law_id
  tags                        = merge(local.tags, { forge-role = "platform" })
}

module "aks_apps" {
  count                    = local.showcase ? 1 : 0
  source                   = "../../modules/azure-aks"
  name                     = "forge-${var.mode}-apps"
  location                 = var.location
  resource_group_name      = azurerm_resource_group.apps[0].name
  subnet_id                = module.net_apps[0].aks_subnet_id
  api_authorized_ip_ranges = concat(local.api_ips, ["${module.aks_platform.outbound_ip}/32"]) # you + Argo CD hub
  cluster_admin_principal_ids = merge({
    me     = local.me
    argocd = azurerm_user_assigned_identity.workload["argocd"].principal_id
  }, local.extra_admins)
  system_vm_size             = "Standard_D2as_v5"
  spot_pool                  = { vm_size = var.spot_vm_size, max_count = 3 }
  istio_revision             = var.istio_revision
  zones                      = var.zones
  log_analytics_workspace_id = local.law_id
  tags                       = merge(local.tags, { forge-role = "apps" })
}

module "aks_dr" {
  count                    = local.dr ? 1 : 0
  source                   = "../../modules/azure-aks"
  name                     = "forge-${var.mode}-dr"
  location                 = var.dr_location
  resource_group_name      = azurerm_resource_group.dr[0].name
  subnet_id                = module.net_dr[0].aks_subnet_id
  api_authorized_ip_ranges = concat(local.api_ips, ["${module.aks_platform.outbound_ip}/32"])
  cluster_admin_principal_ids = merge({
    me     = local.me
    argocd = azurerm_user_assigned_identity.workload["argocd"].principal_id
  }, local.extra_admins)
  system_vm_size = "Standard_D2as_v5"
  spot_pool      = { vm_size = var.spot_vm_size, max_count = 2 }
  istio_revision = var.istio_revision
  zones          = var.dr_zones
  tags           = merge(local.tags, { forge-role = "dr" })
}

# ---------------- Global traffic (showcase) ----------------
# Endpoints (the Azure and EKS ingress addresses) are added by scripts/traffic.sh once the
# ingress gateways have addresses; they live inside this profile and die with it.
resource "azurerm_traffic_manager_profile" "global" {
  count                  = local.showcase ? 1 : 0
  name                   = "tm-forge-${random_string.suffix.result}"
  resource_group_name    = azurerm_resource_group.platform.name
  traffic_routing_method = "Priority"
  tags                   = local.tags
  dns_config {
    relative_name = "forge-${random_string.suffix.result}"
    ttl           = 30
  }
  monitor_config {
    protocol                     = "HTTP"
    port                         = 80
    path                         = "/healthz"
    interval_in_seconds          = 10
    timeout_in_seconds           = 5
    tolerated_number_of_failures = 2
  }
}

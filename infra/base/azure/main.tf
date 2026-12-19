data "azurerm_client_config" "current" {}
data "azurerm_subscription" "current" {}

locals {
  suffix = substr(sha256(data.azurerm_subscription.current.subscription_id), 0, 6)
  tags = {
    application = "forge"
    layer       = "base"
    owner       = var.owner_email
    managed-by  = "terraform"
  }
}

resource "azurerm_resource_group" "base" {
  name     = "rg-forge-base"
  location = var.location
  tags     = local.tags
}

# ---------------------------------------------------------------------------
# Key Vault for long-lived secrets (GitHub token for Backstage, demo API keys).
# Kept in the base layer: a deleted vault keeps its name reserved for 90 days,
# so creating and deleting one on every showcase run would cause name clashes.
# ---------------------------------------------------------------------------
resource "azurerm_key_vault" "base" {
  name                          = "kv-forge-${local.suffix}"
  location                      = var.location
  resource_group_name           = azurerm_resource_group.base.name
  tenant_id                     = data.azurerm_client_config.current.tenant_id
  sku_name                      = "standard"
  rbac_authorization_enabled    = true
  purge_protection_enabled      = true
  soft_delete_retention_days    = 90
  public_network_access_enabled = true # no VNet in the base layer; the firewall below denies everyone else
  tags                          = local.tags
  network_acls {
    default_action = "Deny"
    bypass         = "AzureServices"
    ip_rules       = [var.admin_ip]
  }
}

resource "azurerm_role_assignment" "kv_me" {
  scope                = azurerm_key_vault.base.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

# ---------------------------------------------------------------------------
# Azure OpenAI: billed per token only, so it costs nothing while idle.
# Free-trial subscriptions cannot create it (0 quota): AZ_OPENAI_ENABLED=false until you upgrade.
# Local (key) auth is OFF: the AI gateway signs in with Workload Identity.
# ---------------------------------------------------------------------------
resource "azurerm_cognitive_account" "openai" {
  count                         = var.openai_enabled ? 1 : 0
  name                          = "oai-forge-${local.suffix}"
  location                      = var.openai_location
  resource_group_name           = azurerm_resource_group.base.name
  kind                          = "OpenAI"
  sku_name                      = "S0"
  custom_subdomain_name         = "oai-forge-${local.suffix}"
  local_auth_enabled            = false
  public_network_access_enabled = true
  tags                          = local.tags
}

resource "azurerm_cognitive_deployment" "default" {
  name                 = "forge-default"
  count                = var.openai_enabled ? 1 : 0
  cognitive_account_id = azurerm_cognitive_account.openai[0].id
  model {
    format  = "OpenAI"
    name    = var.openai_model.name
    version = var.openai_model.version
  }
  sku {
    name     = var.openai_model.sku
    capacity = var.openai_model.capacity
  }
}

# ---------------------------------------------------------------------------
# Spend guard-rail: subscription budget with email alerts.
# ---------------------------------------------------------------------------
resource "azurerm_consumption_budget_subscription" "monthly" {
  name            = "forge-monthly"
  subscription_id = data.azurerm_subscription.current.id
  amount          = var.monthly_budget
  time_grain      = "Monthly"
  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", timestamp())
  }
  dynamic "notification" {
    for_each = { "50" = "Actual", "80" = "Actual", "100" = "Actual", "120" = "Forecasted" }
    content {
      enabled        = true
      threshold      = tonumber(notification.key)
      operator       = "GreaterThanOrEqualTo"
      threshold_type = notification.value
      contact_emails = [var.owner_email]
    }
  }
  lifecycle { ignore_changes = [time_period] }
}

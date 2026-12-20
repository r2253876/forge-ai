# ---------------------------------------------------------------------------
# Workload identities (no secrets anywhere). Each one trusts exactly one Kubernetes
# service account on the cluster where that component runs.
#
#   argocd       platform cluster  → admin on the apps and DR clusters (Argo CD hub)
#                                    + AWS role via the federation stack (no AWS keys)
#   crossplane   platform cluster  → creates Azure resources ONLY in the crossplane RG
#                                    (Crossplane and the Pathwright self-service API)
#   ai-gateway   apps cluster      → calls Azure OpenAI (Entra auth, keys are disabled)
#   backstage    platform cluster  → reads its GitHub token from the base Key Vault
# ---------------------------------------------------------------------------
locals {
  platform_issuer = module.aks_platform.oidc_issuer_url
  workload_ids = {
    argocd = {
      issuer = local.platform_issuer
      subjects = [
        "system:serviceaccount:argocd:argocd-application-controller",
        "system:serviceaccount:argocd:argocd-server",
        "system:serviceaccount:argocd:argocd-applicationset-controller",
      ]
    }
    crossplane = {
      issuer   = local.platform_issuer
      subjects = [
        "system:serviceaccount:crossplane-system:provider-azure",
        "system:serviceaccount:pathwright:pathwright-api", # Pathwright self-service API (same RG-scoped rights)
      ]
    }
    ai-gateway = {
      issuer   = local.apps_cluster.oidc_issuer_url
      subjects = ["system:serviceaccount:forge-ai:ai-gateway"]
    }
    backstage = {
      issuer   = local.platform_issuer
      subjects = ["system:serviceaccount:backstage:backstage"]
    }
  }
}

# A fixed list of names (not local.workload_ids): the identities must not depend on the
# clusters' OIDC issuers, because the apps and DR clusters need the argocd identity first.
resource "azurerm_user_assigned_identity" "workload" {
  for_each            = toset(["argocd", "crossplane", "ai-gateway", "backstage"])
  name                = "id-forge-${var.mode}-${each.key}"
  location            = var.location
  resource_group_name = azurerm_resource_group.platform.name
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "workload" {
  for_each = merge([
    for id, cfg in local.workload_ids : {
      for s in cfg.subjects : "${id}|${s}" => { id = id, subject = s, issuer = cfg.issuer }
    }
  ]...)
  name                = "fic-${replace(element(split(":", each.value.subject), 3), "/[^a-z0-9-]/", "-")}"
  resource_group_name = azurerm_resource_group.platform.name
  parent_id           = azurerm_user_assigned_identity.workload[each.value.id].id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = each.value.issuer
  subject             = each.value.subject
}

resource "azurerm_role_assignment" "crossplane_rg" {
  scope                = azurerm_resource_group.crossplane.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.workload["crossplane"].principal_id
}

resource "azurerm_role_assignment" "crossplane_subnet" {
  scope                = local.apps_net.postgres_subnet_id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.workload["crossplane"].principal_id
}

resource "azurerm_role_assignment" "ai_gateway_openai" {
  count                = try(local.base.openai_account_id, null) == null ? 0 : 1 # OpenAI off: the base layer has no such output
  scope                = try(local.base.openai_account_id, "")
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = azurerm_user_assigned_identity.workload["ai-gateway"].principal_id
}

resource "azurerm_role_assignment" "backstage_kv" {
  scope                = local.base.key_vault_id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.workload["backstage"].principal_id
}

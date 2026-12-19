# ---------------------------------------------------------------------------
# GitHub Actions identities (OIDC, no stored secrets) — split by trust level.
#
#   id-forge-gh-plan    pull requests       Reader + state lock only. A PR that edits a
#                                           workflow can still only READ the subscription.
#   id-forge-gh-deploy  environments only   Contributor + a CONSTRAINED role-assignment right
#                       (lab, showcase,     (it may grant only the roles listed below, never
#                        teardown)          Owner / User Access Administrator / itself more).
#
# Put "Required reviewers" on the lab and showcase environments in GitHub if you want
# a click before anything is created.
# ---------------------------------------------------------------------------
data "azurerm_storage_account" "state" {
  name                = var.tf_state_storage_account
  resource_group_name = var.tf_state_resource_group
}

locals {
  issuer = "https://token.actions.githubusercontent.com"
  # GitHub sends either repo:<owner>/<repo>:... or the ID-based repo:<owner>@<id>/<repo>@<id>:...
  subject_prefixes = distinct(concat(["repo:${var.github_repo}"], var.github_oidc_subject_prefixes))
  identities = {
    plan   = ["pull_request"]
    deploy = ["environment:lab", "environment:showcase", "environment:teardown"]
  }
  # Roles the deploy identity may hand out to the resources it creates.
  assignable_roles = [
    "AcrPull",
    "Network Contributor",
    "Key Vault Secrets User",
    "Key Vault Secrets Officer",
    "Cognitive Services OpenAI User",
    "Monitoring Metrics Publisher",
    "Monitoring Data Reader",
    "Azure Kubernetes Service RBAC Cluster Admin",
    "Azure Kubernetes Service Cluster User Role",
    "Storage Blob Data Contributor",
    "Contributor", # Crossplane's identity, scoped by the stack to the platform resource groups only
  ]
}

resource "azurerm_user_assigned_identity" "gh" {
  for_each            = local.identities
  name                = "id-forge-gh-${each.key}"
  location            = var.location
  resource_group_name = azurerm_resource_group.base.name
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "gh" {
  for_each = merge([
    for id, subjects in local.identities : merge([
      for pi, prefix in local.subject_prefixes : {
        for s in subjects : "${id}|${pi}|${s}" => { id = id, subject = "${prefix}:${s}", short = s, pi = pi }
      }
    ]...)
  ]...)
  name                = replace(replace("gh-${each.value.short}-${each.value.pi}", ":", "-"), "/", "-")
  resource_group_name = azurerm_resource_group.base.name
  parent_id           = azurerm_user_assigned_identity.gh[each.value.id].id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = local.issuer
  subject             = each.value.subject
}

# --- plan identity: read only ---
resource "azurerm_role_assignment" "plan_reader" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Reader"
  principal_id         = azurerm_user_assigned_identity.gh["plan"].principal_id
}

# --- both identities need the state blob (plan takes a lock lease) ---
resource "azurerm_role_assignment" "state" {
  for_each             = local.identities
  scope                = data.azurerm_storage_account.state.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.gh[each.key].principal_id
}

# --- deploy identity: contributor + constrained role assignment ---
resource "azurerm_role_assignment" "deploy_contributor" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.gh["deploy"].principal_id
}

data "azurerm_role_definition" "assignable" {
  for_each = toset(local.assignable_roles)
  name     = each.value
  scope    = data.azurerm_subscription.current.id
}

locals {
  # GuidEquals needs bare GUIDs, not /subscriptions/.../roleDefinitions/<guid> paths
  role_guids = join(", ", [for r in data.azurerm_role_definition.assignable : reverse(split("/", r.role_definition_id))[0]])
  rbac_condition = join(" AND ", [
    "((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${local.role_guids}}))",
    "((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${local.role_guids}}))",
  ])
}

resource "azurerm_role_assignment" "deploy_rbac_constrained" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Role Based Access Control Administrator"
  principal_id         = azurerm_user_assigned_identity.gh["deploy"].principal_id
  condition_version    = "2.0"
  condition            = local.rbac_condition
}

resource "azurerm_role_assignment" "deploy_kv" {
  scope                = azurerm_key_vault.base.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = azurerm_user_assigned_identity.gh["deploy"].principal_id
}

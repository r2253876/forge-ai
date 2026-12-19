# Read by scripts/up.sh to register clusters in Argo CD and to fill gitops/clusters/*.
output "mode" { value = var.mode }
output "tenant_id" { value = data.azurerm_client_config.current.tenant_id }
output "subscription_id" { value = data.azurerm_client_config.current.subscription_id }
output "platform" {
  value = {
    name           = module.aks_platform.name
    resource_group = azurerm_resource_group.platform.name
    fqdn           = module.aks_platform.fqdn
    oidc_issuer    = module.aks_platform.oidc_issuer_url
    outbound_ip    = module.aks_platform.outbound_ip
  }
}
output "apps" {
  value = local.showcase ? {
    name           = one(module.aks_apps).name
    resource_group = one(azurerm_resource_group.apps).name
    fqdn           = one(module.aks_apps).fqdn
  } : null
}
output "dr" {
  value = local.dr ? {
    name           = one(module.aks_dr).name
    resource_group = one(azurerm_resource_group.dr).name
    fqdn           = one(module.aks_dr).fqdn
  } : null
}
output "identities" {
  value = { for k, v in azurerm_user_assigned_identity.workload : k => v.client_id }
}
output "crossplane" {
  value = {
    resource_group     = azurerm_resource_group.crossplane.name
    postgres_subnet_id = local.apps_net.postgres_subnet_id
    postgres_dns_zone  = azurerm_private_dns_zone.postgres.id
  }
}
output "openai" {
  value = { endpoint = try(local.base.openai_endpoint, ""), deployment = try(local.base.openai_deployment, "") } # empty when OpenAI is off
}
output "key_vault_name" { value = local.base.key_vault_name }
output "traffic_manager_fqdn" {
  value = one(azurerm_traffic_manager_profile.global[*].fqdn)
}
output "traffic_manager_name" {
  value = one(azurerm_traffic_manager_profile.global[*].name)
}

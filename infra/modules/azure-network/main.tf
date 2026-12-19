# Forge AI · spoke network for one AKS cluster.
# Lean on purpose (personal lab): no NAT gateway (~$33/month idle) — clusters use the
# load balancer for outbound. Subnets for nodes, private endpoints and Crossplane-made
# PostgreSQL servers. Web traffic only from your IP and Azure Traffic Manager probes.
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = ">= 4.40.0, < 5.0.0" }
  }
}

variable "name" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "address_space" { type = string } # a /16, e.g. 10.40.0.0/16
variable "admin_ip" { type = string }
variable "tags" { type = map(string) }

locals {
  aks  = cidrsubnet(var.address_space, 6, 0) # /22
  pe   = cidrsubnet(var.address_space, 8, 4) # /24
  psql = cidrsubnet(var.address_space, 8, 5) # /24
}

resource "azurerm_virtual_network" "this" {
  name                = "vnet-${var.name}"
  location            = var.location
  resource_group_name = var.resource_group_name
  address_space       = [var.address_space]
  tags                = var.tags
}

resource "azurerm_subnet" "aks" {
  name                 = "snet-aks"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [local.aks]
}

resource "azurerm_subnet" "private_endpoints" {
  name                              = "snet-private-endpoints"
  resource_group_name               = var.resource_group_name
  virtual_network_name              = azurerm_virtual_network.this.name
  address_prefixes                  = [local.pe]
  private_endpoint_network_policies = "Enabled"
}

resource "azurerm_subnet" "postgres" {
  name                 = "snet-postgres"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [local.psql]
  delegation {
    name = "postgres"
    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_network_security_group" "aks" {
  name                = "nsg-${var.name}-aks"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  security_rule {
    name                       = "allow-web-from-admin"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_ranges    = ["80", "443"]
    source_address_prefix      = var.admin_ip
    destination_address_prefix = "*"
  }
  security_rule {
    name                       = "allow-traffic-manager-probes"
    priority                   = 110
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_ranges    = ["80", "443"]
    source_address_prefix      = "AzureTrafficManager"
    destination_address_prefix = "*"
  }
  security_rule {
    name                       = "deny-web-from-internet"
    priority                   = 400
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_ranges    = ["80", "443"]
    source_address_prefix      = "Internet"
    destination_address_prefix = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "aks" {
  subnet_id                 = azurerm_subnet.aks.id
  network_security_group_id = azurerm_network_security_group.aks.id
}

output "vnet_id" { value = azurerm_virtual_network.this.id }
output "aks_subnet_id" { value = azurerm_subnet.aks.id }
output "private_endpoints_subnet_id" { value = azurerm_subnet.private_endpoints.id }
output "postgres_subnet_id" { value = azurerm_subnet.postgres.id }
output "nsg_name" { value = azurerm_network_security_group.aks.name }

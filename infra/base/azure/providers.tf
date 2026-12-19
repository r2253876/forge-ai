# Forge AI · base layer (Azure). Stays up permanently; costs about $1/month when idle.
terraform {
  required_version = ">= 1.10.0"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = ">= 4.40.0, < 5.0.0" }
    azuread = { source = "hashicorp/azuread", version = "~> 3.4" }
  }
  backend "azurerm" {
    use_azuread_auth = true
    key              = "base-azure.tfstate"
  }
}

provider "azurerm" {
  storage_use_azuread = true
  features {
    key_vault { purge_soft_delete_on_destroy = false }
    cognitive_account { purge_soft_delete_on_destroy = false }
  }
}

# Forge AI · Azure stack (created by `make up`, deleted by `make down`).
terraform {
  required_version = ">= 1.10.0"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = ">= 4.40.0, < 5.0.0" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
  }
  backend "azurerm" {
    use_azuread_auth = true
    # key is passed by the scripts: stack-azure-<mode>.tfstate
  }
}

provider "azurerm" {
  storage_use_azuread = true
  features {
    resource_group {
      # The Crossplane resource group may still hold databases Crossplane created;
      # deleting the group with everything in it is exactly what `make down` wants.
      prevent_deletion_if_contains_resources = false
    }
  }
}

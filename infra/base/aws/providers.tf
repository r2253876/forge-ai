# Forge AI · base layer (AWS). Stays up permanently; costs cents per month.
terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = { source = "hashicorp/aws", version = ">= 6.0.0, < 7.0.0" }
  }
  backend "s3" {
    key          = "base-aws.tfstate"
    use_lockfile = true # S3 native locking, no DynamoDB table
    encrypt      = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { application = "forge", layer = "base", owner = var.owner_email, managed-by = "terraform" }
  }
}

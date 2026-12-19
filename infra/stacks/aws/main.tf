# Forge AI · AWS stack (showcase only): the second cloud.
#   VPC with PUBLIC subnets only — no NAT gateway (~$33/month idle each).
#   EKS Auto Mode: AWS runs the nodes, load balancers and storage drivers; nodes come
#   and go with demand (Spot node pool added from GitOps). API reachable only from
#   your IP and the Azure platform cluster (Argo CD hub).
terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = { source = "hashicorp/aws", version = ">= 6.0.0, < 7.0.0" }
  }
  backend "s3" {
    use_lockfile = true
    encrypt      = true
    # key is passed by the scripts: stack-aws-<mode>.tfstate
  }
}

variable "region" {
  type    = string
  default = "ap-south-1"
}
variable "mode" {
  type    = string
  default = "showcase"
}
variable "owner_email" { type = string }
variable "admin_ip" { type = string }
variable "extra_api_cidrs" {
  description = "Added on the second apply: the Azure platform cluster's outbound IP (Argo CD hub)."
  type        = list(string)
  default     = []
}
variable "kubernetes_version" {
  type    = string
  default = null # EKS default
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      application = "forge"
      layer       = "stack"
      forge-env   = var.mode
      owner       = var.owner_email
      managed-by  = "terraform"
    }
  }
}

data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  name = "forge-${var.mode}"
  azs  = slice(data.aws_availability_zones.available.names, 0, 3)
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.0"

  name                    = local.name
  cidr                    = "10.50.0.0/16"
  azs                     = local.azs
  public_subnets          = [for i in range(3) : cidrsubnet("10.50.0.0/16", 4, i)]
  map_public_ip_on_launch = true
  enable_nat_gateway      = false
  public_subnet_tags = {
    "kubernetes.io/role/elb" = "1"
  }
}

module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 21.0"

  name               = local.name
  kubernetes_version = var.kubernetes_version

  endpoint_public_access       = true
  endpoint_private_access      = true
  endpoint_public_access_cidrs = concat([var.admin_ip], var.extra_api_cidrs)

  enable_cluster_creator_admin_permissions = true
  authentication_mode                      = "API"

  compute_config = {
    enabled    = true
    node_pools = ["system", "general-purpose"]
  }

  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.public_subnets

  # Names must start with forge- (the deploy role may only manage forge-* IAM)
  iam_role_name                 = "${local.name}-cluster"
  iam_role_use_name_prefix      = false
  node_iam_role_name            = "${local.name}-node"
  node_iam_role_use_name_prefix = false
}

output "cluster_name" { value = module.eks.cluster_name }
output "cluster_endpoint" { value = module.eks.cluster_endpoint }
output "cluster_ca" {
  value     = module.eks.cluster_certificate_authority_data
  sensitive = true
}
output "vpc_id" { value = module.vpc.vpc_id }
output "public_subnets" { value = module.vpc.public_subnets }

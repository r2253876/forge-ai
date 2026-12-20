# Forge AI · cross-cloud federation (showcase only). Applied after both clusters exist.
#
# AWS trusts the Azure platform cluster's OIDC issuer, so Argo CD and Crossplane running
# on AKS get short-lived AWS credentials from their Kubernetes service-account tokens.
# No AWS access keys exist anywhere — the same pattern as Workload Identity on Azure.
terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = { source = "hashicorp/aws", version = ">= 6.0.0, < 7.0.0" }
  }
  backend "s3" {
    use_lockfile = true
    encrypt      = true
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
variable "platform_oidc_issuer" {
  description = "OIDC issuer URL of the Azure platform cluster (terraform output platform.oidc_issuer)."
  type        = string
}
variable "eks_cluster_name" { type = string }

provider "aws" {
  region = var.region
  default_tags {
    tags = { application = "forge", layer = "stack", forge-env = var.mode, owner = var.owner_email, managed-by = "terraform" }
  }
}

data "aws_caller_identity" "current" {}

locals {
  roles = {
    argocd = [
      "system:serviceaccount:argocd:argocd-application-controller",
      "system:serviceaccount:argocd:argocd-server",
      "system:serviceaccount:argocd:argocd-applicationset-controller",
    ]
    crossplane = ["system:serviceaccount:crossplane-system:provider-aws"]
  }
}

resource "aws_iam_openid_connect_provider" "aks_platform" {
  url            = var.platform_oidc_issuer
  client_id_list = ["sts.amazonaws.com"]
}

# Condition keys must name the provider exactly as IAM stored it. AKS issuer URLs end with "/",
# which IAM keeps, so take the name from the provider's ARN instead of rebuilding it.
locals {
  issuer_key = element(split("oidc-provider/", aws_iam_openid_connect_provider.aks_platform.arn), 1)
}

data "aws_iam_policy_document" "trust" {
  for_each = local.roles
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.aks_platform.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.issuer_key}:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "${local.issuer_key}:sub"
      values   = each.value
    }
  }
}

resource "aws_iam_role" "this" {
  for_each           = local.roles
  name               = "forge-${var.mode}-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.trust[each.key].json
}

# Argo CD → cluster admin on EKS through an access entry (no aws-auth ConfigMap).
resource "aws_eks_access_entry" "argocd" {
  cluster_name  = var.eks_cluster_name
  principal_arn = aws_iam_role.this["argocd"].arn
}

resource "aws_eks_access_policy_association" "argocd" {
  cluster_name  = var.eks_cluster_name
  principal_arn = aws_iam_role.this["argocd"].arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy"
  access_scope { type = "cluster" }
  depends_on = [aws_eks_access_entry.argocd]
}

# Crossplane → may create only forge-xp-* databases and buckets, always tagged.
data "aws_iam_policy_document" "crossplane" {
  statement {
    sid       = "RdsForgeOnly"
    actions   = ["rds:*"]
    resources = ["arn:aws:rds:${var.region}:${data.aws_caller_identity.current.account_id}:*:forge-xp-*"]
  }
  statement {
    sid       = "S3ForgeOnly"
    actions   = ["s3:*"]
    resources = ["arn:aws:s3:::forge-xp-*", "arn:aws:s3:::forge-xp-*/*"]
  }
  statement {
    sid = "NetworkingForDatabases"
    actions = [
      "ec2:Describe*", "ec2:CreateSecurityGroup", "ec2:DeleteSecurityGroup",
      "ec2:AuthorizeSecurityGroupIngress", "ec2:RevokeSecurityGroupIngress", "ec2:CreateTags",
      "rds:Describe*", "rds:ListTagsForResource",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "crossplane" {
  name   = "forge-${var.mode}-crossplane"
  role   = aws_iam_role.this["crossplane"].id
  policy = data.aws_iam_policy_document.crossplane.json
}

output "role_arns" { value = { for k, v in aws_iam_role.this : k => v.arn } }

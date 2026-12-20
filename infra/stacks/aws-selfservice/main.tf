# Forge AI · Pathwright self-service on AWS (lab). Applied by scripts/up.sh after the Azure stack.
#
# AWS trusts the AKS platform cluster's OIDC issuer for ONE service account
# (pathwright/pathwright-api). The Pathwright API swaps its Kubernetes token for short-lived
# AWS credentials — no AWS keys exist anywhere. The role may only create, read and delete
# Pathwright resources: names start with "pw-", instances must be tagged pathwright=true and
# be t3.micro/t3.small; database classes are limited by the API (RDS IAM has no class condition).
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
  default = "lab"
}
variable "owner_email" { type = string }
variable "platform_oidc_issuer" {
  description = "OIDC issuer URL of the Azure platform cluster (terraform output platform.oidc_issuer)."
  type        = string
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { application = "forge", layer = "stack", forge-env = var.mode, owner = var.owner_email, managed-by = "terraform" }
  }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  acct = data.aws_caller_identity.current.account_id
  p    = data.aws_partition.current.partition
  r    = var.region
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
      values   = ["system:serviceaccount:pathwright:pathwright-api"]
    }
  }
}

resource "aws_iam_role" "pathwright" {
  name                 = "forge-${var.mode}-pathwright"
  description          = "Pathwright self-service API on the AKS platform cluster (web identity, no keys)"
  assume_role_policy   = data.aws_iam_policy_document.trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "pathwright" {
  statement {
    sid = "S3PathwrightBuckets"
    actions = [
      "s3:CreateBucket", "s3:DeleteBucket", "s3:GetBucketLocation", "s3:GetBucketTagging", "s3:PutBucketTagging",
      "s3:PutBucketVersioning", "s3:PutBucketPublicAccessBlock", "s3:PutEncryptionConfiguration",
    ]
    resources = ["arn:${local.p}:s3:::pw-*"]
  }
  statement {
    sid       = "S3List"
    actions   = ["s3:ListAllMyBuckets"]
    resources = ["*"]
  }
  statement {
    sid       = "DynamoPathwrightTables"
    actions   = ["dynamodb:CreateTable", "dynamodb:DeleteTable", "dynamodb:DescribeTable", "dynamodb:TagResource", "dynamodb:ListTagsOfResource"]
    resources = ["arn:${local.p}:dynamodb:${local.r}:${local.acct}:table/pw-*"]
  }
  statement {
    sid       = "DynamoList"
    actions   = ["dynamodb:ListTables"]
    resources = ["*"]
  }
  statement {
    sid     = "RdsPathwrightDatabases"
    actions = ["rds:CreateDBInstance", "rds:DeleteDBInstance", "rds:AddTagsToResource"]
    resources = [
      "arn:${local.p}:rds:${local.r}:${local.acct}:db:pw-*",
      "arn:${local.p}:rds:${local.r}:${local.acct}:subgrp:*",
      "arn:${local.p}:rds:${local.r}:${local.acct}:og:*",
      "arn:${local.p}:rds:${local.r}:${local.acct}:pg:*",
      "arn:${local.p}:rds:${local.r}:${local.acct}:secgrp:*",
    ]
  }
  statement {
    sid       = "RdsRead"
    actions   = ["rds:DescribeDBInstances", "rds:ListTagsForResource"]
    resources = ["*"]
  }
  statement {
    sid       = "RdsServiceLinkedRole"
    actions   = ["iam:CreateServiceLinkedRole"]
    resources = ["arn:${local.p}:iam::${local.acct}:role/aws-service-role/rds.amazonaws.com/*"]
    condition {
      test     = "StringEquals"
      variable = "iam:AWSServiceName"
      values   = ["rds.amazonaws.com"]
    }
  }
  statement {
    sid       = "Ec2RunOnlyTaggedSmallT3"
    actions   = ["ec2:RunInstances"]
    resources = ["arn:${local.p}:ec2:${local.r}:${local.acct}:instance/*"]
    condition {
      test     = "StringEquals"
      variable = "ec2:InstanceType"
      values   = ["t3.micro", "t3.small"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/pathwright"
      values   = ["true"]
    }
  }
  statement {
    sid     = "Ec2RunSupportingResources"
    actions = ["ec2:RunInstances"]
    resources = [
      "arn:${local.p}:ec2:${local.r}:${local.acct}:volume/*",
      "arn:${local.p}:ec2:${local.r}:${local.acct}:network-interface/*",
      "arn:${local.p}:ec2:${local.r}:${local.acct}:subnet/*",
      "arn:${local.p}:ec2:${local.r}:${local.acct}:security-group/*",
      "arn:${local.p}:ec2:${local.r}::image/*",
    ]
  }
  statement {
    sid       = "Ec2TagOnLaunch"
    actions   = ["ec2:CreateTags"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "ec2:CreateAction"
      values   = ["RunInstances"]
    }
  }
  statement {
    sid       = "Ec2TerminatePathwrightOnly"
    actions   = ["ec2:TerminateInstances"]
    resources = ["arn:${local.p}:ec2:${local.r}:${local.acct}:instance/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/pathwright"
      values   = ["true"]
    }
  }
  statement {
    sid       = "Ec2Read"
    actions   = ["ec2:DescribeInstances", "ec2:DescribeImages", "ec2:DescribeSubnets", "ec2:DescribeVpcs"]
    resources = ["*"]
  }
  statement {
    sid       = "LatestAmazonLinuxImage"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:${local.p}:ssm:${local.r}::parameter/aws/service/ami-amazon-linux-latest/*"]
  }
}

resource "aws_iam_role_policy" "pathwright" {
  name   = "pathwright-self-service"
  role   = aws_iam_role.pathwright.id
  policy = data.aws_iam_policy_document.pathwright.json
}

output "role_arn" { value = aws_iam_role.pathwright.arn }

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  account = data.aws_caller_identity.current.account_id
  arn     = "arn:${data.aws_partition.current.partition}"
}

# ---------------------------------------------------------------------------
# GitHub Actions OIDC — the same split as Azure:
#   forge-gh-plan    pull requests only        ReadOnlyAccess + state bucket
#   forge-gh-deploy  environments only         PowerUser + IAM limited to forge-* names
# ---------------------------------------------------------------------------
# One GitHub OIDC provider per AWS account. When it already exists (created by hand for the
# keyless bootstrap role), pass its ARN in existing_github_oidc_provider_arn and it is reused.
resource "aws_iam_openid_connect_provider" "github" {
  count          = var.existing_github_oidc_provider_arn == "" ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

locals {
  # GitHub sends either repo:<owner>/<repo>:... or the ID-based repo:<owner>@<id>/<repo>@<id>:...
  subject_prefixes = distinct(concat(["repo:${var.github_repo}"], var.github_oidc_subject_prefixes))
  github_oidc_arn  = var.existing_github_oidc_provider_arn != "" ? var.existing_github_oidc_provider_arn : aws_iam_openid_connect_provider.github[0].arn
}

data "aws_iam_policy_document" "trust" {
  for_each = {
    plan   = [for p in local.subject_prefixes : "${p}:pull_request"]
    deploy = flatten([for p in local.subject_prefixes : [for e in ["lab", "showcase", "teardown"] : "${p}:environment:${e}"]])
  }
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.github_oidc_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = each.value
    }
  }
}

resource "aws_iam_role" "gh" {
  for_each             = data.aws_iam_policy_document.trust
  name                 = "forge-gh-${each.key}"
  assume_role_policy   = each.value.json
  max_session_duration = 7200
}

resource "aws_iam_role_policy_attachment" "plan_readonly" {
  role       = aws_iam_role.gh["plan"].name
  policy_arn = "${local.arn}:iam::aws:policy/ReadOnlyAccess"
}

resource "aws_iam_role_policy_attachment" "deploy_poweruser" {
  role       = aws_iam_role.gh["deploy"].name
  policy_arn = "${local.arn}:iam::aws:policy/PowerUserAccess"
}

data "aws_iam_policy_document" "state" {
  statement {
    actions   = ["s3:ListBucket"]
    resources = ["${local.arn}:s3:::${var.tf_state_bucket}"]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${local.arn}:s3:::${var.tf_state_bucket}/*"]
  }
}

resource "aws_iam_policy" "state" {
  name   = "forge-tfstate-access"
  policy = data.aws_iam_policy_document.state.json
}

resource "aws_iam_role_policy_attachment" "state" {
  for_each   = aws_iam_role.gh
  role       = each.value.name
  policy_arn = aws_iam_policy.state.arn
}

# PowerUser has no IAM. EKS needs roles, so allow IAM only on forge-* names.
data "aws_iam_policy_document" "iam_forge" {
  statement {
    sid = "ManageForgeIam"
    actions = [
      "iam:CreateRole", "iam:DeleteRole", "iam:GetRole", "iam:TagRole", "iam:UntagRole", "iam:UpdateRole",
      "iam:UpdateAssumeRolePolicy", "iam:PassRole", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies",
      "iam:AttachRolePolicy", "iam:DetachRolePolicy", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:GetRolePolicy",
      "iam:CreatePolicy", "iam:DeletePolicy", "iam:GetPolicy", "iam:GetPolicyVersion", "iam:ListPolicyVersions",
      "iam:CreatePolicyVersion", "iam:DeletePolicyVersion", "iam:TagPolicy",
      "iam:CreateInstanceProfile", "iam:DeleteInstanceProfile", "iam:GetInstanceProfile",
      "iam:AddRoleToInstanceProfile", "iam:RemoveRoleFromInstanceProfile", "iam:TagInstanceProfile",
      "iam:ListInstanceProfilesForRole",
    ]
    resources = [
      "${local.arn}:iam::${local.account}:role/forge-*",
      "${local.arn}:iam::${local.account}:policy/forge-*",
      "${local.arn}:iam::${local.account}:instance-profile/forge-*",
    ]
  }
  statement {
    sid = "OidcProvidersForClusters"
    actions = [
      "iam:CreateOpenIDConnectProvider", "iam:DeleteOpenIDConnectProvider", "iam:GetOpenIDConnectProvider",
      "iam:TagOpenIDConnectProvider", "iam:UpdateOpenIDConnectProviderThumbprint",
      "iam:AddClientIDToOpenIDConnectProvider", "iam:ListOpenIDConnectProviders",
    ]
    resources = ["*"]
  }
  statement {
    sid       = "ServiceLinkedRoles"
    actions   = ["iam:CreateServiceLinkedRole"]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "iam_forge" {
  name   = "forge-deploy-iam"
  policy = data.aws_iam_policy_document.iam_forge.json
}

resource "aws_iam_role_policy_attachment" "deploy_iam" {
  role       = aws_iam_role.gh["deploy"].name
  policy_arn = aws_iam_policy.iam_forge.arn
}

# ---------------------------------------------------------------------------
# Spend guard-rail
# ---------------------------------------------------------------------------
resource "aws_budgets_budget" "monthly" {
  name         = "forge-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"
  dynamic "notification" {
    for_each = { "50" = "ACTUAL", "80" = "ACTUAL", "100" = "ACTUAL", "120" = "FORECASTED" }
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = tonumber(notification.key)
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value
      subscriber_email_addresses = [var.owner_email]
    }
  }
}

output "gh_plan_role_arn" { value = aws_iam_role.gh["plan"].arn }
output "gh_deploy_role_arn" { value = aws_iam_role.gh["deploy"].arn }
output "account_id" { value = local.account }

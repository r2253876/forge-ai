variable "region" {
  type    = string
  default = "ap-south-1"
}
variable "owner_email" { type = string }
variable "github_repo" { type = string }
variable "tf_state_bucket" { type = string }
variable "monthly_budget" {
  type    = number
  default = 15
}
variable "existing_github_oidc_provider_arn" {
  description = "ARN of a GitHub OIDC provider that already exists in the account (e.g. made for the bootstrap role). Empty = create one."
  type        = string
  default     = ""
}

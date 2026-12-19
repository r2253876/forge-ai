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

variable "location" {
  type    = string
  default = "centralindia"
}
variable "openai_location" {
  description = "Region of the Azure OpenAI account (must offer the model below)."
  type        = string
  default     = "centralindia"
}
variable "owner_email" { type = string }
variable "admin_ip" {
  description = "Your public IP in CIDR form; allowed through the Key Vault firewall."
  type        = string
}
variable "github_repo" {
  description = "owner/repo that GitHub Actions runs from."
  type        = string
}
variable "tf_state_storage_account" { type = string }
variable "tf_state_resource_group" {
  type    = string
  default = "rg-forge-tfstate"
}
variable "monthly_budget" {
  type    = number
  default = 20
}
variable "openai_model" {
  description = "Model behind the 'forge-default' deployment. Pick a small, cheap model."
  type = object({
    name     = string
    version  = string
    sku      = string
    capacity = number # thousands of tokens per minute
  })
  default = { name = "gpt-4.1-mini", version = "2025-04-14", sku = "GlobalStandard", capacity = 20 }
}
variable "openai_enabled" {
  description = "Create the Azure OpenAI account. Free-trial subscriptions get 0 quota: keep false until you upgrade to pay-as-you-go."
  type        = bool
  default     = true
}
variable "github_oidc_subject_prefixes" {
  description = "Extra GitHub OIDC subject prefixes to trust besides repo:<owner>/<repo>, e.g. the ID-based form repo:<owner>@<owner-id>/<repo>@<repo-id> that GitHub now sends. Set by the pipeline."
  type        = list(string)
  default     = []
}

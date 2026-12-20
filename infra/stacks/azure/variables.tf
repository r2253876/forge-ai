variable "mode" {
  description = "lab = one AKS cluster runs everything; showcase = platform + apps clusters (+ DR on demand)."
  type        = string
  validation {
    condition     = contains(["lab", "showcase"], var.mode)
    error_message = "mode must be lab or showcase."
  }
}
variable "location" {
  type    = string
  default = "centralindia"
}
variable "dr_location" {
  type    = string
  default = "indiasouthcentral"
}
variable "dr_enabled" {
  description = "showcase only: also create the DR cluster (for the failover scene)."
  type        = bool
  default     = false
}
variable "istio_revision" {
  description = "Set by the scripts from: az aks mesh get-revisions"
  type        = string
}
variable "owner_email" { type = string }
variable "admin_ip" { type = string }
variable "tf_state_storage_account" { type = string }
variable "tf_state_resource_group" {
  type    = string
  default = "rg-forge-tfstate"
}
variable "extra_api_ips" {
  description = "Extra IPs/CIDRs allowed on the cluster APIs (the scripts add the GitHub runner of a CI run)."
  type        = list(string)
  default     = []
}
variable "platform_vm_size" {
  description = "Node size of the platform cluster. Standard_D4as_v5 (4 vCPU/16 GiB) is the safe default; AKS does not allow B-series system nodes."
  type        = string
  default     = "Standard_D4as_v5"
}
variable "spot_vm_size" {
  description = "Node size of the Spot pools (scale from 0; up to ~90% cheaper, can be evicted)."
  type        = string
  default     = "Standard_D4as_v5"
}
variable "lab_spot_pool" {
  description = "lab only: add the Spot pool (min 0 nodes). false = only the one platform node."
  type        = bool
  default     = true
}
variable "monitoring_enabled" {
  description = "Container Insights + Log Analytics (capped at 0.5 GB/day). false saves up to ~$1.50/day."
  type        = bool
  default     = true
}
variable "extra_cluster_admin_ids" {
  description = "Entra object IDs (users or groups) that get AKS RBAC Cluster Admin on every cluster, e.g. your own (az ad signed-in-user show --query id -o tsv)."
  type        = list(string)
  default     = []
}
variable "zones" {
  description = "Availability zones for cluster nodes in var.location, e.g. [\"2\"]. Empty = no zone pinning."
  type        = list(string)
  default     = []
}
variable "dr_zones" {
  description = "Availability zones for the DR cluster. Empty = no zone pinning."
  type        = list(string)
  default     = []
}

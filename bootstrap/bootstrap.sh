#!/usr/bin/env bash
# One-time: create the places Terraform keeps its state, in both clouds.
#   Azure: storage account (Entra ID auth only, versioning, soft delete, delete lock)
#   AWS:   S3 bucket (versioned, encrypted, public access blocked; Terraform uses S3 native locking)
# Everything else in the base layer is Terraform (infra/base). Safe to run again.
source "$(dirname "$0")/../scripts/lib.sh"
need az aws

log "Azure: subscription $AZ_SUBSCRIPTION_ID"
az account set --subscription "$AZ_SUBSCRIPTION_ID"
for p in Microsoft.ContainerService Microsoft.Network Microsoft.KeyVault Microsoft.Storage \
         Microsoft.OperationalInsights Microsoft.Insights Microsoft.ManagedIdentity \
         Microsoft.CognitiveServices Microsoft.DBforPostgreSQL Microsoft.Consumption \
         Microsoft.CostManagement Microsoft.Monitor Microsoft.AlertsManagement; do
  az provider register --namespace "$p" --output none
done

az group create -n "$TF_STATE_RG" -l "$AZ_LOCATION" --tags application=forge layer=base --output none
if ! az storage account show -n "$TF_STATE_SA" -g "$TF_STATE_RG" >/dev/null 2>&1; then
  az storage account create -n "$TF_STATE_SA" -g "$TF_STATE_RG" -l "$AZ_LOCATION" \
    --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 \
    --allow-blob-public-access false --allow-shared-key-access false \
    --tags application=forge layer=base --output none
fi
az storage account blob-service-properties update -n "$TF_STATE_SA" -g "$TF_STATE_RG" \
  --enable-versioning true --enable-delete-retention true --delete-retention-days 14 --output none
SA_ID="$(az storage account show -n "$TF_STATE_SA" -g "$TF_STATE_RG" --query id -o tsv)"
az_me
az role assignment create --assignee-object-id "$ME_ID" --assignee-principal-type "$ME_TYPE" \
  --role "Storage Blob Data Contributor" --scope "$SA_ID" --output none 2>/dev/null || true
log "waiting 30s for the storage role to become active"; sleep 30
az storage container create --name tfstate --account-name "$TF_STATE_SA" --auth-mode login --output none
az lock create --name keep-terraform-state --lock-type CanNotDelete -g "$TF_STATE_RG" --output none 2>/dev/null || true

log "AWS: account $AWS_ACCOUNT_ID, region $AWS_REGION, bucket $TF_STATE_BUCKET"
[ "$(aws sts get-caller-identity --query Account --output text)" = "$AWS_ACCOUNT_ID" ] \
  || die "AWS_PROFILE=$AWS_PROFILE is not account $AWS_ACCOUNT_ID"
if ! aws s3api head-bucket --bucket "$TF_STATE_BUCKET" 2>/dev/null; then
  aws s3api create-bucket --bucket "$TF_STATE_BUCKET" --region "$AWS_REGION" \
    --create-bucket-configuration LocationConstraint="$AWS_REGION" >/dev/null
fi
aws s3api put-bucket-versioning --bucket "$TF_STATE_BUCKET" --versioning-configuration Status=Enabled
aws s3api put-public-access-block --bucket "$TF_STATE_BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$TF_STATE_BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-bucket-tagging --bucket "$TF_STATE_BUCKET" --tagging 'TagSet=[{Key=application,Value=forge},{Key=layer,Value=base}]'

cat <<OUT

State storage is ready.
  Azure: $TF_STATE_RG / $TF_STATE_SA / tfstate
  AWS:   s3://$TF_STATE_BUCKET
Next:  make base-up
OUT

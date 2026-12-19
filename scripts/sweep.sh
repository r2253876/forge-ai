#!/usr/bin/env bash
# Find (and with --delete, remove) anything left over from a Forge AI environment.
# Looks for: resources tagged forge-env=<mode> in Azure and AWS, Crossplane-made
# forge-xp-* databases/buckets, and AWS load balancers / volumes created by EKS.
#   scripts/sweep.sh showcase            list only
#   scripts/sweep.sh showcase --delete   list and delete
source "$(dirname "$0")/lib.sh"
MODE="${1:?mode}"; DELETE=false; [ "${2:-}" = "--delete" ] && DELETE=true
FOUND=0

log "Azure: resource groups rg-forge-$MODE-*"
for rg in $(az group list --query "[?starts_with(name, 'rg-forge-$MODE-')].name" -o tsv); do
  FOUND=$((FOUND+1)); echo "   $rg"
  $DELETE && az group delete -n "$rg" --yes --no-wait
done
log "Azure: resources tagged forge-env=$MODE outside those groups"
az resource list --tag "forge-env=$MODE" --query "[].{id:id}" -o tsv | grep -v "/resourceGroups/rg-forge-$MODE-" | while read -r id; do
  echo "   $id"; $DELETE && az resource delete --ids "$id" --output none || true
done

log "AWS: resources tagged forge-env=$MODE"
aws resourcegroupstaggingapi get-resources --tag-filters "Key=forge-env,Values=$MODE" \
  --query 'ResourceTagMappingList[].ResourceARN' --output text | tr '\t' '\n' | sed '/^$/d' | sed 's/^/   /' || true

log "AWS: Crossplane databases forge-xp-*"
for db in $(aws rds describe-db-instances --query "DBInstances[?starts_with(DBInstanceIdentifier, 'forge-xp-')].DBInstanceIdentifier" --output text); do
  FOUND=$((FOUND+1)); echo "   rds $db"
  $DELETE && aws rds delete-db-instance --db-instance-identifier "$db" --skip-final-snapshot --delete-automated-backups >/dev/null
done
log "AWS: Crossplane buckets forge-xp-*"
for b in $(aws s3api list-buckets --query "Buckets[?starts_with(Name, 'forge-xp-')].Name" --output text); do
  FOUND=$((FOUND+1)); echo "   s3 $b"
  $DELETE && aws s3 rb "s3://$b" --force >/dev/null
done
log "AWS: load balancers and volumes left by EKS cluster forge-$MODE"
for lb in $(aws elbv2 describe-load-balancers --query 'LoadBalancers[].LoadBalancerArn' --output text); do
  if grep -q "forge-$MODE" <<<"$(aws elbv2 describe-tags --resource-arns "$lb" --query 'TagDescriptions[0].Tags[]' --output text)"; then
    FOUND=$((FOUND+1)); echo "   elb $lb"; $DELETE && aws elbv2 delete-load-balancer --load-balancer-arn "$lb"
  fi
done
for v in $(aws ec2 describe-volumes --filters "Name=tag:eks:cluster-name,Values=forge-$MODE" "Name=status,Values=available" \
            --query 'Volumes[].VolumeId' --output text); do
  FOUND=$((FOUND+1)); echo "   ebs $v"; $DELETE && aws ec2 delete-volume --volume-id "$v"
done

if [ "$FOUND" = "0" ]; then log "nothing left over — clean"; else
  $DELETE && log "$FOUND item(s) deleted or being deleted" || warn "$FOUND item(s) found — run with --delete to remove"
fi

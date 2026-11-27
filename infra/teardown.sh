#!/usr/bin/env bash
# Deletes everything so you stop paying (run after marking).
set -euo pipefail
REGION="${AWS_REGION:-eu-west-2}"
CLUSTER="crb-cluster"
read -r -p "Delete all Conference Room Booking resources? Type yes: " ok
[ "$ok" = "yes" ] || exit 0
for s in auth locations weather booking notifier frontend; do
  aws ecs update-service --cluster "$CLUSTER" --service "crb-$s" --desired-count 0 --region "$REGION" >/dev/null 2>&1 || true
  aws ecs delete-service --cluster "$CLUSTER" --service "crb-$s" --force --region "$REGION" >/dev/null 2>&1 || true
done
aws cloudformation delete-stack --stack-name crb-platform --region "$REGION"
echo "Stack deletion started. ECR images are kept; delete the crb/* repos by hand if you want them gone."

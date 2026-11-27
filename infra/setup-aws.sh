#!/usr/bin/env bash
# One-off AWS setup. Run it in AWS CloudShell (the >_ icon in the console) from
# the repo root:  bash infra/setup-aws.sh
#
# It makes the ECR repos and deploys the CloudFormation platform stack (cluster,
# load balancer, service discovery, SQS, IAM, secrets). The GitHub Actions
# pipeline builds the images and creates/updates the ECS services afterwards.
set -euo pipefail

REGION="${AWS_REGION:-eu-west-2}"
STACK="crb-platform"
SERVICES="auth weather locations booking frontend notifier"

if [ -z "${MONGO_URI:-}" ]; then
  echo "Set your MongoDB Atlas connection string first, e.g.:"
  echo "  export MONGO_URI='mongodb+srv://user:pass@cluster.xxxx.mongodb.net/?retryWrites=true&w=majority'"
  exit 1
fi

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com"
echo "Account $ACCOUNT, region $REGION"

echo "==> ECR repositories"
for s in $SERVICES; do
  aws ecr describe-repositories --repository-names "crb/$s" --region "$REGION" >/dev/null 2>&1 \
    || aws ecr create-repository --repository-name "crb/$s" --region "$REGION" >/dev/null
  echo "    crb/$s"
done

echo "==> Finding the default VPC and its subnets"
VPC_ID=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true \
  --query 'Vpcs[0].VpcId' --output text --region "$REGION")
SUBNETS=$(aws ec2 describe-subnets --filters Name=vpc-id,Values="$VPC_ID" \
  --query 'Subnets[].SubnetId' --output text --region "$REGION" | tr '\t' ',')
echo "    VPC $VPC_ID"
echo "    Subnets $SUBNETS"

echo "==> Deploying CloudFormation stack $STACK (a few minutes)"
aws cloudformation deploy \
  --template-file infra/platform.yaml \
  --stack-name "$STACK" \
  --region "$REGION" \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides VpcId="$VPC_ID" SubnetIds="$SUBNETS" MongoUri="$MONGO_URI"

ALB_URL=$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='AlbUrl'].OutputValue" --output text)

cat <<EOF

=============================================================
 Platform is up.

 Website (after the first deploy):  $ALB_URL
 Weather API:                       $ALB_URL/forecast?location=London&date=YYYY-MM-DD

 Add these as GitHub repository VARIABLES
 (Settings > Secrets and variables > Actions > Variables):
   AWS_REGION    = $REGION
   ECR_REGISTRY  = $REGISTRY

 Next: bash infra/setup-github-oidc.sh <github-user>/<repo>
=============================================================
EOF

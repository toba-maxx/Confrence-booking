#!/usr/bin/env bash
# Lets GitHub Actions log in to AWS with OpenID Connect, so no access keys are
# stored in GitHub. Run in CloudShell after setup-aws.sh:
#   bash infra/setup-github-oidc.sh <github-user>/<repo>
set -euo pipefail

REPO="${1:?usage: setup-github-oidc.sh <github-user>/<repo>}"
REGION="${AWS_REGION:-eu-west-2}"
ROLE="crb-github-actions"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
OIDC_ARN="arn:aws:iam::${ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"

# the GitHub OIDC provider only needs to exist once per account
if ! aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN" >/dev/null 2>&1; then
  echo "==> Adding GitHub as an OIDC provider"
  aws iam create-open-id-connect-provider \
    --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com \
    --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1 >/dev/null
fi

# GitHub may send the OIDC "sub" claim in its immutable-ID form
# (repo:owner@<owner-id>/name@<repo-id>:ref:...) instead of repo:owner/name:ref:...
# Trust both, pinning the IDs so a renamed/recreated repo can't take over the role.
IDS=$(curl -fsS "https://api.github.com/repos/${REPO}" \
  | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['owner']['id'],d['id'])") \
  || { echo "Could not look up GitHub IDs for $REPO (is it public and spelled right?)" >&2; exit 1; }
read -r OWNER_ID REPO_ID <<<"$IDS"
SUB_ID_FORM="repo:${REPO%%/*}@${OWNER_ID}/${REPO#*/}@${REPO_ID}:ref:refs/heads/main"

echo "==> Role $ROLE that trusts pushes to main in $REPO"
TRUST=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Federated": "$OIDC_ARN" },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": ["repo:${REPO}:ref:refs/heads/main", "${SUB_ID_FORM}"]
      }
    }
  }]
}
EOF
)
aws iam create-role --role-name "$ROLE" --assume-role-policy-document "$TRUST" >/dev/null 2>&1 \
  || aws iam update-assume-role-policy --role-name "$ROLE" --policy-document "$TRUST"

# permissions the pipeline needs: push images, manage ECS, pass the two roles
PERMS=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*" },
    { "Effect": "Allow",
      "Action": ["ecr:BatchCheckLayerAvailability","ecr:CompleteLayerUpload","ecr:InitiateLayerUpload","ecr:PutImage","ecr:UploadLayerPart","ecr:BatchGetImage","ecr:GetDownloadUrlForLayer"],
      "Resource": "arn:aws:ecr:${REGION}:${ACCOUNT}:repository/crb/*" },
    { "Effect": "Allow",
      "Action": ["ecs:RegisterTaskDefinition","ecs:DescribeServices","ecs:CreateService","ecs:UpdateService","ecs:DescribeTaskDefinition","ecs:ListTasks","ecs:DescribeTasks"],
      "Resource": "*" },
    { "Effect": "Allow",
      "Action": ["elasticloadbalancing:DescribeTargetGroups","elasticloadbalancing:DescribeLoadBalancers","servicediscovery:GetService","servicediscovery:ListServices","cloudformation:DescribeStacks"],
      "Resource": "*" },
    { "Effect": "Allow", "Action": "iam:PassRole",
      "Resource": ["arn:aws:iam::${ACCOUNT}:role/crb-*"] }
  ]
}
EOF
)
aws iam put-role-policy --role-name "$ROLE" --policy-name crb-pipeline --policy-document "$PERMS"
ROLE_ARN=$(aws iam get-role --role-name "$ROLE" --query 'Role.Arn' --output text)

cat <<EOF

=============================================================
 Add this as a GitHub repository SECRET
 (Settings > Secrets and variables > Actions > Secrets):

   AWS_ROLE_ARN = $ROLE_ARN

 It's a role to assume, not an access key - nothing secret is stored.
=============================================================
EOF

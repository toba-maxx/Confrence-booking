#!/usr/bin/env bash
# Deploys one image tag to ECS. The pipeline calls this after pushing images,
# but you can run it by hand too (as long as the images are already in ECR).
#   IMAGE_TAG=<git-sha> bash infra/deploy.sh
#
# For each service it renders the task definition, registers a new revision and
# then creates the ECS service (first run) or rolls it out (later runs). ECS
# moves traffic only when the new tasks pass their health checks, and the
# deployment circuit breaker rolls back on its own if they don't.
set -euo pipefail

REGION="${AWS_REGION:-eu-west-2}"
STACK="crb-platform"
CLUSTER="crb-cluster"
TAG="${IMAGE_TAG:?set IMAGE_TAG to the image tag to deploy}"
REGISTRY="${ECR_REGISTRY:?set ECR_REGISTRY, e.g. 123456789012.dkr.ecr.eu-west-2.amazonaws.com}"

# pull every stack output into a NAME=value list we can read from
out() { echo "$OUTPUTS" | awk -F'\t' -v k="$1" '$1==k{print $2}'; }
OUTPUTS=$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output text)

EXECUTION_ROLE=$(out ExecutionRoleArn)
TASK_ROLE=$(out TaskRoleArn)
LOG_GROUP=$(out LogGroupName)
JWT_SECRET_ARN=$(out JwtSecretArn)
MONGO_SECRET_ARN=$(out MongoSecretArn)
SESSION_SECRET_ARN=$(out SessionSecretArn)
QUEUE_URL=$(out QueueUrl)
SG=$(out ServiceSecurityGroup)
SUBNETS=$(out Subnets)
export REGION EXECUTION_ROLE TASK_ROLE LOG_GROUP JWT_SECRET_ARN MONGO_SECRET_ARN SESSION_SECRET_ARN QUEUE_URL
NET="awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=ENABLED}"
CB="deploymentCircuitBreaker={enable=true,rollback=true}"

deploy_one() {
  local svc=$1; shift
  IMAGE="$REGISTRY/crb/$svc:$TAG"
  export IMAGE
  echo "==> $svc  ($IMAGE)"

  # fill the placeholders in the task definition and register a new revision
  envsubst < "infra/taskdefs/$svc.json" > "/tmp/$svc.json"
  local taskdef
  taskdef=$(aws ecs register-task-definition --cli-input-json "file:///tmp/$svc.json" \
    --region "$REGION" --query 'taskDefinition.taskDefinitionArn' --output text)

  # does the ECS service already exist?
  local exists
  exists=$(aws ecs describe-services --cluster "$CLUSTER" --services "crb-$svc" --region "$REGION" \
    --query "services[?status=='ACTIVE'].serviceName" --output text)

  if [ -n "$exists" ]; then
    aws ecs update-service --cluster "$CLUSTER" --service "crb-$svc" \
      --task-definition "$taskdef" --force-new-deployment --region "$REGION" >/dev/null
  else
    aws ecs create-service --cluster "$CLUSTER" --service-name "crb-$svc" \
      --task-definition "$taskdef" --desired-count 1 --launch-type FARGATE \
      --network-configuration "$NET" --deployment-configuration "$CB" \
      --region "$REGION" "$@" >/dev/null
  fi
}

FRONTEND_TG=$(out FrontendTargetGroupArn)
WEATHER_TG=$(out WeatherTargetGroupArn)

deploy_one auth       --service-registries "registryArn=$(out AuthDiscoveryArn)"
deploy_one locations  --service-registries "registryArn=$(out LocationsDiscoveryArn)"
deploy_one weather    --service-registries "registryArn=$(out WeatherDiscoveryArn)" \
                      --load-balancers "targetGroupArn=$WEATHER_TG,containerName=weather,containerPort=8000" \
                      --health-check-grace-period-seconds 60
deploy_one booking    --service-registries "registryArn=$(out BookingDiscoveryArn)"
deploy_one notifier
deploy_one frontend   --load-balancers "targetGroupArn=$FRONTEND_TG,containerName=frontend,containerPort=8000" \
                      --health-check-grace-period-seconds 60

echo "==> Waiting for the services to settle"
aws ecs wait services-stable --cluster "$CLUSTER" --region "$REGION" \
  --services crb-auth crb-locations crb-weather crb-booking crb-notifier crb-frontend

echo "Done. $(out AlbUrl)"

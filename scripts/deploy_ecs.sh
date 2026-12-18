#!/usr/bin/env bash
# Deploy de uma imagem já publicada no ECR para o ECS Fargate.
#   uso: ECS_CLUSTER=jornada-producao ./scripts/deploy_ecs.sh <imagem>
# Passos: 1) roda as migrações numa task avulsa e espera o sucesso;
#         2) registra novas revisões das task definitions com a imagem nova;
#         3) atualiza os serviços (rolling update) e espera estabilizar.
# Usado pelos pipelines do GitHub Actions (deploy.yml) e do Bitbucket.
set -euo pipefail

IMAGEM="${1:?informe a imagem}"
CLUSTER="${ECS_CLUSTER:?defina ECS_CLUSTER}"
PREFIXO="${PREFIXO_SERVICOS:-jornada}"
SERVICOS=(api worker beat notificacoes)

# Registra uma nova revisão da task definition trocando só a imagem; imprime o ARN.
nova_revisao() {
  aws ecs describe-task-definition --task-definition "$1" --query 'taskDefinition' --output json \
    | jq --arg img "$IMAGEM" '.containerDefinitions[0].image = $img
        | del(.taskDefinitionArn, .revision, .status, .requiresAttributes,
              .compatibilities, .registeredAt, .registeredBy)' \
    > /tmp/taskdef.json
  aws ecs register-task-definition --cli-input-json file:///tmp/taskdef.json \
    --query 'taskDefinition.taskDefinitionArn' --output text
}

echo ">> migrações"
REDE=$(aws ecs describe-services --cluster "$CLUSTER" --services "$PREFIXO-api" \
  --query 'services[0].networkConfiguration' --output json)
TASK=$(aws ecs run-task --cluster "$CLUSTER" --launch-type FARGATE \
  --task-definition "$(nova_revisao "$PREFIXO-migracao")" \
  --network-configuration "$REDE" --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK"
CODIGO=$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK" \
  --query 'tasks[0].containers[0].exitCode' --output text)
[ "$CODIGO" = "0" ] || { echo "migração falhou (exit $CODIGO)"; exit 1; }

for s in "${SERVICOS[@]}"; do
  echo ">> atualizando $PREFIXO-$s"
  aws ecs update-service --cluster "$CLUSTER" --service "$PREFIXO-$s" \
    --task-definition "$(nova_revisao "$PREFIXO-$s")" > /dev/null
done

echo ">> aguardando estabilizar (circuit breaker do ECS faz rollback se falhar)"
aws ecs wait services-stable --cluster "$CLUSTER" \
  --services $(printf "$PREFIXO-%s " "${SERVICOS[@]}")
echo ">> deploy concluído: $IMAGEM"

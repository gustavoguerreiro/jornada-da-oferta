# ECS Fargate: roda os containers sem gerenciar servidores (sem EC2 para corrigir/escalar).
# Cluster -> task definitions (a "receita" de cada container) -> services (mantêm N
# cópias rodando, fazem rolling update e substituem tarefas que morrem).

resource "aws_ecs_cluster" "principal" {
  name = local.prefixo

  setting {
    name  = "containerInsights" # métricas de CPU/memória por serviço no CloudWatch
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  for_each          = merge(local.servicos, { migracao = local.migracao })
  name              = "/ecs/${local.prefixo}/${each.key}"
  retention_in_days = local.producao ? 90 : 14
}

resource "aws_ecs_task_definition" "app" {
  for_each = merge(local.servicos, { migracao = local.migracao })

  family                   = "${var.nome}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.memoria
  execution_role_arn       = aws_iam_role.execucao.arn
  task_role_arn            = aws_iam_role.tarefa.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([{
    name        = "app"
    image       = var.imagem
    essential   = true
    command     = each.value.comando
    environment = local.ambiente_app
    secrets     = local.segredos_app

    portMappings = each.key == "api" ? [{ containerPort = 8000, protocol = "tcp" }] : []

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.app[each.key].name
        awslogs-region        = var.regiao
        awslogs-stream-prefix = each.key
      }
    }

    # Celery faz "warm shutdown" no SIGTERM: termina a tarefa atual antes de sair.
    stopTimeout = each.key == "worker" ? 120 : 30
  }])
}

resource "aws_ecs_service" "app" {
  for_each = local.servicos

  name            = "${var.nome}-${each.key}"
  cluster         = aws_ecs_cluster.principal.id
  task_definition = aws_ecs_task_definition.app[each.key].arn
  launch_type     = "FARGATE"
  desired_count = (
    each.key == "api" ? var.api_tarefas_min :
    each.key == "worker" ? var.worker_tarefas_min :
    each.key == "beat" ? 1 : 2
  )

  network_configuration {
    subnets          = module.vpc.private_subnets
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = false
  }

  # O beat é o agendador: NUNCA pode haver dois (cada evento seria agendado em dobro).
  # Por isso o deploy dele derruba o antigo antes de subir o novo.
  deployment_maximum_percent         = each.key == "beat" ? 100 : 200
  deployment_minimum_healthy_percent = each.key == "beat" ? 0 : 100

  # Se as novas tarefas não ficarem saudáveis, o ECS volta sozinho para a versão anterior.
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  dynamic "load_balancer" {
    for_each = each.key == "api" ? [1] : []
    content {
      target_group_arn = aws_lb_target_group.api.arn
      container_name   = "app"
      container_port   = 8000
    }
  }

  # Depois da criação, quem troca a imagem é o pipeline (scripts/deploy_ecs.sh) e quem
  # ajusta a quantidade é o autoscaling: o Terraform não deve desfazer isso.
  lifecycle {
    ignore_changes = [task_definition, desired_count]
  }

  depends_on = [aws_lb_listener.http]
}

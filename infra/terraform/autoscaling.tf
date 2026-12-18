# Autoscaling horizontal:
# - API: pela CPU média (alvo 60%).
# - Worker: pelo TAMANHO DA FILA no RabbitMQ. CPU não é um bom sinal para workers que
#   passam a maior parte do tempo esperando APIs externas: o que importa é se o trabalho
#   está acumulando.

resource "aws_appautoscaling_target" "api" {
  service_namespace  = "ecs"
  scalable_dimension = "ecs:service:DesiredCount"
  resource_id        = "service/${aws_ecs_cluster.principal.name}/${aws_ecs_service.app["api"].name}"
  min_capacity       = var.api_tarefas_min
  max_capacity       = var.api_tarefas_max
}

resource "aws_appautoscaling_policy" "api_cpu" {
  name               = "${local.prefixo}-api-cpu"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.api.service_namespace
  scalable_dimension = aws_appautoscaling_target.api.scalable_dimension
  resource_id        = aws_appautoscaling_target.api.resource_id

  target_tracking_scaling_policy_configuration {
    target_value       = 60
    scale_in_cooldown  = 300 # desce devagar
    scale_out_cooldown = 60  # sobe rápido
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
  }
}

resource "aws_appautoscaling_target" "worker" {
  service_namespace  = "ecs"
  scalable_dimension = "ecs:service:DesiredCount"
  resource_id        = "service/${aws_ecs_cluster.principal.name}/${aws_ecs_service.app["worker"].name}"
  min_capacity       = var.worker_tarefas_min
  max_capacity       = var.worker_tarefas_max
}

resource "aws_appautoscaling_policy" "worker_fila" {
  name               = "${local.prefixo}-worker-fila"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.worker.service_namespace
  scalable_dimension = aws_appautoscaling_target.worker.scalable_dimension
  resource_id        = aws_appautoscaling_target.worker.resource_id

  target_tracking_scaling_policy_configuration {
    target_value       = 100 # mensagens prontas na fila do broker
    scale_in_cooldown  = 300
    scale_out_cooldown = 60

    customized_metric_specification {
      namespace   = "AWS/AmazonMQ"
      metric_name = "MessageReadyCount"
      statistic   = "Average"
      dimensions {
        name  = "Broker"
        value = aws_mq_broker.rabbitmq.broker_name
      }
    }
  }
}

# Senhas geradas pelo Terraform e guardadas no Secrets Manager. As tarefas ECS recebem as
# URLs como variáveis de ambiente injetadas na inicialização: a senha nunca aparece na
# task definition, no código nem no repositório.
# (Atenção: valores gerados ficam no state do Terraform, por isso o state vai para um
# bucket S3 criptografado e com acesso restrito.)

resource "random_password" "postgres" {
  length  = 32
  special = false
}

resource "random_password" "rabbitmq" {
  length  = 32
  special = false
}

resource "random_password" "redis" {
  length  = 32
  special = false
}

resource "aws_secretsmanager_secret" "app" {
  name                    = "${local.prefixo}/app"
  description             = "URLs de conexao da aplicacao (Postgres, Redis, RabbitMQ)"
  recovery_window_in_days = local.producao ? 30 : 0
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id = aws_secretsmanager_secret.app.id
  secret_string = jsonencode({
    JORNADA_DATABASE_URL          = "postgresql+asyncpg://jornada:${random_password.postgres.result}@${aws_db_instance.postgres.address}:5432/jornada"
    JORNADA_REDIS_URL             = "rediss://:${random_password.redis.result}@${aws_elasticache_replication_group.redis.primary_endpoint_address}:6379/0"
    JORNADA_CELERY_RESULT_BACKEND = "rediss://:${random_password.redis.result}@${aws_elasticache_replication_group.redis.primary_endpoint_address}:6379/1?ssl_cert_reqs=required"
    # Amazon MQ expõe AMQPS (TLS) na porta 5671
    JORNADA_RABBITMQ_URL = "amqps://jornada:${random_password.rabbitmq.result}@${replace(aws_mq_broker.rabbitmq.instances[0].endpoints[0], "amqps://", "")}"
  })
}

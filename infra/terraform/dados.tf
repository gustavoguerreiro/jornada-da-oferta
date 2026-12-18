# ---------------------------------------------------------------- PostgreSQL (RDS)
resource "aws_db_subnet_group" "postgres" {
  name       = local.prefixo
  subnet_ids = module.vpc.private_subnets
}

resource "aws_db_parameter_group" "postgres" {
  name   = "${local.prefixo}-pg16"
  family = "postgres16"

  # Loga queries lentas (> 500 ms): primeira pista em investigação de performance.
  parameter {
    name  = "log_min_duration_statement"
    value = "500"
  }
  # Mata transações esquecidas abertas (segurando locks) depois de 60 s.
  parameter {
    name  = "idle_in_transaction_session_timeout"
    value = "60000"
  }
}

resource "aws_db_instance" "postgres" {
  identifier     = local.prefixo
  engine         = "postgres"
  engine_version = "16"
  instance_class = var.classe_banco

  db_name  = "jornada"
  username = "jornada"
  password = random_password.postgres.result

  allocated_storage     = 20
  max_allocated_storage = 100 # autoscaling de disco
  storage_type          = "gp3"
  storage_encrypted     = true

  db_subnet_group_name   = aws_db_subnet_group.postgres.name
  vpc_security_group_ids = [aws_security_group.dados["postgres"].id]
  parameter_group_name   = aws_db_parameter_group.postgres.name
  publicly_accessible    = false

  # Produção: réplica síncrona em outra AZ (failover automático), backups mais longos e
  # proteção contra exclusão acidental.
  multi_az                     = local.producao
  backup_retention_period      = local.producao ? 14 : 1
  deletion_protection          = local.producao
  skip_final_snapshot          = !local.producao
  final_snapshot_identifier    = local.producao ? "${local.prefixo}-final" : null
  performance_insights_enabled = true
  auto_minor_version_upgrade   = true
}

# ---------------------------------------------------------------- Redis (ElastiCache)
resource "aws_elasticache_subnet_group" "redis" {
  name       = local.prefixo
  subnet_ids = module.vpc.private_subnets
}

resource "aws_elasticache_replication_group" "redis" {
  replication_group_id = local.prefixo
  description          = "Cache, idempotencia, rate limit e resultados do Celery"
  engine               = "redis"
  engine_version       = "7.1"
  node_type            = var.tipo_no_redis
  port                 = 6379

  # Produção: primário + réplica em outra AZ com failover automático.
  num_cache_clusters         = local.producao ? 2 : 1
  automatic_failover_enabled = local.producao
  multi_az_enabled           = local.producao

  subnet_group_name  = aws_elasticache_subnet_group.redis.name
  security_group_ids = [aws_security_group.dados["redis"].id]

  at_rest_encryption_enabled = true
  transit_encryption_enabled = true # por isso a URL é rediss:// (com TLS)
  auth_token                 = random_password.redis.result
}

# ---------------------------------------------------------------- RabbitMQ (Amazon MQ)
resource "aws_mq_broker" "rabbitmq" {
  broker_name        = local.prefixo
  engine_type        = "RabbitMQ"
  engine_version     = "3.13"
  host_instance_type = var.tipo_instancia_mq

  # Produção: cluster de 3 nós em AZs diferentes (filas quorum sobrevivem à perda de um nó).
  deployment_mode = local.producao ? "CLUSTER_MULTI_AZ" : "SINGLE_INSTANCE"
  subnet_ids      = local.producao ? module.vpc.private_subnets : [module.vpc.private_subnets[0]]

  security_groups            = [aws_security_group.dados["rabbitmq"].id]
  publicly_accessible        = false
  auto_minor_version_upgrade = true

  user {
    username = "jornada"
    password = random_password.rabbitmq.result
  }

  logs {
    general = true
  }
}

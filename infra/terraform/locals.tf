locals {
  prefixo  = "${var.nome}-${var.ambiente}"
  producao = var.ambiente == "producao"

  # Os quatro processos usam a MESMA imagem; só muda o comando.
  servicos = {
    api = {
      comando = null # usa o CMD do Dockerfile (uvicorn)
      cpu     = 512
      memoria = 1024
    }
    worker = {
      comando = ["celery", "-A", "jornada.worker.celery_app", "worker", "-Q", "ofertas,integracoes,outbox", "--concurrency", "4"]
      cpu     = 1024
      memoria = 2048
    }
    beat = {
      comando = ["celery", "-A", "jornada.worker.celery_app", "beat", "--schedule", "/tmp/celerybeat-schedule"]
      cpu     = 256
      memoria = 512
    }
    notificacoes = {
      comando = ["python", "-m", "jornada.notificacoes.consumidor"]
      cpu     = 256
      memoria = 512
    }
  }

  # Task avulsa (não é serviço): roda as migrações antes de cada deploy.
  migracao = {
    comando = ["alembic", "upgrade", "head"]
    cpu     = 256
    memoria = 512
  }

  # Variáveis não sensíveis vão em texto; URLs com senha vêm do Secrets Manager.
  ambiente_app = [
    { name = "JORNADA_AMBIENTE", value = var.ambiente },
    { name = "JORNADA_NIVEL_LOG", value = "INFO" },
    { name = "JORNADA_SIMULADOR_URL", value = "https://parceiros.exemplo.com.br" },
  ]
  segredos_app = [
    for chave in ["JORNADA_DATABASE_URL", "JORNADA_REDIS_URL", "JORNADA_CELERY_RESULT_BACKEND", "JORNADA_RABBITMQ_URL"] :
    { name = chave, valueFrom = "${aws_secretsmanager_secret.app.arn}:${chave}::" }
  ]
}

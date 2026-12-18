"""Configuração do Celery (broker: RabbitMQ, resultados: Redis)."""

from celery import Celery
from kombu import Exchange, Queue

from jornada.config import obter_configuracoes
from jornada.logs import configurar_logs

config = obter_configuracoes()
configurar_logs(config.nivel_log)

app = Celery("jornada", broker=config.rabbitmq_url, backend=config.celery_result_backend)

padrao = Exchange("celery", type="direct", durable=True)

app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    result_expires=3600,
    timezone="UTC",
    # Confiabilidade: a mensagem só sai da fila DEPOIS que a tarefa termina. Se o worker
    # morrer no meio, outro worker pega a tarefa. Por isso todas as tarefas são idempotentes.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # tarefas com I/O externo e duração variável
    task_time_limit=120,
    task_soft_time_limit=90,
    broker_connection_retry_on_startup=True,
    # Filas separadas: integrações lentas não atrasam o relay de eventos nem o matching.
    task_queues=(
        Queue("ofertas", padrao, routing_key="ofertas", durable=True),
        Queue("integracoes", padrao, routing_key="integracoes", durable=True),
        Queue("outbox", padrao, routing_key="outbox", durable=True),
    ),
    task_default_queue="ofertas",
    task_routes={
        "jornada.enriquecer_oferta": {"queue": "integracoes"},
        "jornada.emitir_mtr": {"queue": "integracoes"},
        "jornada.calcular_matching": {"queue": "ofertas"},
        "jornada.publicar_eventos_outbox": {"queue": "outbox"},
    },
    beat_schedule={
        "relay-outbox": {
            "task": "jornada.publicar_eventos_outbox",
            "schedule": config.intervalo_relay_outbox_segundos,
            "options": {"expires": config.intervalo_relay_outbox_segundos * 5},
        },
    },
)

app.autodiscover_tasks(["jornada.worker"], related_name="tarefas", force=True)

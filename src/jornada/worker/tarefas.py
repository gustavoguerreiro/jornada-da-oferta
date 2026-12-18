"""Tarefas Celery.

O código de negócio é assíncrono (asyncpg, httpx, redis.asyncio). Cada tarefa roda num
event loop próprio via `asyncio.run`, com recursos sem pool de conexões (ver `db.py`).
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from celery import Task

from jornada.config import obter_configuracoes
from jornada.eventos import publicar_pendentes
from jornada.integracoes.http import ErroIntegracao
from jornada.recursos import Recursos, abrir_recursos
from jornada.servicos import coletas, ofertas
from jornada.worker.celery_app import app
from jornada.worker.publicador import PublicadorRabbit

logger = logging.getLogger(__name__)

RETRY_INTEGRACAO: dict[str, Any] = {
    "autoretry_for": (ErroIntegracao,),
    "retry_backoff": 2,  # 2s, 4s, 8s... com jitter
    "retry_backoff_max": 300,
    "retry_jitter": True,
    "max_retries": 8,
}


def executar[T](fn: Callable[[Recursos], Awaitable[T]]) -> T:
    async def _rodar() -> T:
        async with abrir_recursos(obter_configuracoes(), sem_pool=True) as recursos:
            return await fn(recursos)

    return asyncio.run(_rodar())


@app.task(name="jornada.enriquecer_oferta", bind=True, **RETRY_INTEGRACAO)
def enriquecer_oferta(self: Task, oferta_id: str) -> str | None:
    status = executar(
        lambda r: ofertas.enriquecer_oferta(r.sessoes, uuid.UUID(oferta_id), r.enderecos, r.cotacao)
    )
    logger.info("Oferta %s enriquecida: %s (tentativa %s)", oferta_id, status, self.request.retries)
    return None if status is None else str(status)


@app.task(name="jornada.calcular_matching")
def calcular_matching(oferta_id: str) -> list[str]:
    async def _fn(r: Recursos) -> list[str]:
        async with r.sessoes() as sessao:
            sugestoes = await ofertas.calcular_matching(
                sessao, uuid.UUID(oferta_id), r.config.matching_top_k
            )
            return [str(s.comprador_id) for s in sugestoes]

    compradores = executar(_fn)
    logger.info("Matching da oferta %s: %d compradores", oferta_id, len(compradores))
    return compradores


@app.task(name="jornada.emitir_mtr", bind=True, **RETRY_INTEGRACAO)
def emitir_mtr(self: Task, coleta_id: str) -> str | None:
    numero = executar(lambda r: coletas.emitir_mtr(r.sessoes, uuid.UUID(coleta_id), r.mtr))
    logger.info("MTR da coleta %s: %s (tentativa %s)", coleta_id, numero, self.request.retries)
    return numero


# Eventos que disparam o próximo passo da jornada (coreografia via outbox).
GATILHOS: dict[str, Task] = {
    "oferta.criada": enriquecer_oferta,
    "oferta.aberta": calcular_matching,
    "coleta.agendada": emitir_mtr,
}
CHAVE_ID = {
    "oferta.criada": "oferta_id",
    "oferta.aberta": "oferta_id",
    "coleta.agendada": "coleta_id",
}


def disparar_gatilhos(tipo: str, mensagem: dict[str, Any]) -> None:
    tarefa = GATILHOS.get(tipo)
    if tarefa is not None:
        tarefa.apply_async(
            args=[mensagem["dados"][CHAVE_ID[tipo]]],
            task_id=f"{tipo}:{mensagem['evento_id']}",  # rastreável a partir do evento
        )


@app.task(name="jornada.publicar_eventos_outbox", ignore_result=True)
def publicar_eventos_outbox() -> int:
    config = obter_configuracoes()
    with PublicadorRabbit(config.rabbitmq_url, config.exchange_eventos, disparar_gatilhos) as pub:
        total = executar(lambda r: publicar_pendentes(r.sessoes, pub, config.lote_relay_outbox))
    if total:
        logger.info("Relay do outbox publicou %d evento(s)", total)
    return total

"""Microsserviço de notificações: consome eventos de domínio do RabbitMQ.

Topologia:
    exchange `jornada.eventos` (topic)
        └── fila `notificacoes.eventos`  (bindings: oferta.*, proposta.*, matching.*, coleta.*)
              └── falha definitiva -> DLX `jornada.eventos.dlx` -> fila `notificacoes.dlq`

Política de erro: na primeira falha a mensagem volta para a fila (requeue). Se falhar de
novo na reentrega, vai para a DLQ, para análise manual sem travar o consumo das demais.

Execução: python -m jornada.notificacoes.consumidor
"""

import asyncio
import logging
from typing import Any

from kombu import Connection, Exchange, Message, Queue, binding
from kombu.mixins import ConsumerMixin

from jornada.config import Configuracoes, obter_configuracoes
from jornada.db import criar_engine, criar_fabrica_sessoes
from jornada.logs import configurar_logs
from jornada.servicos.notificacoes import processar_evento

logger = logging.getLogger(__name__)

BINDINGS = ("oferta.*", "proposta.*", "matching.*", "coleta.*")


def montar_filas(config: Configuracoes) -> tuple[Queue, Queue]:
    exchange = Exchange(config.exchange_eventos, type="topic", durable=True)
    dlx = Exchange(f"{config.exchange_eventos}.dlx", type="fanout", durable=True)
    dlq = Queue("notificacoes.dlq", dlx, durable=True)
    fila = Queue(
        "notificacoes.eventos",
        bindings=[binding(exchange, routing_key=rk) for rk in BINDINGS],
        durable=True,
        queue_arguments={"x-dead-letter-exchange": dlx.name},
    )
    return fila, dlq


class ConsumidorNotificacoes(ConsumerMixin):  # type: ignore[misc]
    def __init__(self, conexao: Connection, config: Configuracoes) -> None:
        self.connection = conexao
        self.fila, self.dlq = montar_filas(config)
        # Um event loop persistente para o processo: engine/pool criados uma única vez.
        self.loop = asyncio.new_event_loop()
        self.engine = criar_engine(config.database_url)
        self.sessoes = criar_fabrica_sessoes(self.engine)

    def get_consumers(self, consumer_cls: Any, channel: Any) -> list[Any]:
        self.dlq(channel).declare()
        return [
            consumer_cls(
                queues=[self.fila], callbacks=[self.ao_receber], accept=["json"], prefetch_count=10
            )
        ]

    def ao_receber(self, corpo: dict[str, Any], mensagem: Message) -> None:
        try:
            criadas = self.loop.run_until_complete(self._processar(corpo))
        except Exception:
            reentrega = bool(mensagem.delivery_info.get("redelivered"))
            logger.exception("Falha ao processar evento %s", corpo.get("evento_id"))
            if reentrega:
                mensagem.reject(requeue=False)  # vai para a DLQ
            else:
                mensagem.requeue()
            return
        logger.info(
            "Evento %s (%s): %d notificação(ões)", corpo["evento_id"], corpo["tipo"], criadas
        )
        mensagem.ack()

    async def _processar(self, corpo: dict[str, Any]) -> int:
        async with self.sessoes() as sessao:
            return await processar_evento(sessao, corpo)

    def encerrar(self) -> None:
        self.loop.run_until_complete(self.engine.dispose())
        self.loop.close()


def main() -> None:  # pragma: no cover - laço infinito de produção
    config = obter_configuracoes()
    configurar_logs(config.nivel_log)
    with Connection(config.rabbitmq_url, heartbeat=30) as conexao:
        consumidor = ConsumidorNotificacoes(conexao, config)
        logger.info("Serviço de notificações consumindo %s", BINDINGS)
        try:
            consumidor.run()
        finally:
            consumidor.encerrar()


if __name__ == "__main__":  # pragma: no cover
    main()

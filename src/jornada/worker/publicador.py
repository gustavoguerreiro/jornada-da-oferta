"""Publicação dos eventos de domínio no RabbitMQ (exchange do tipo topic)."""

from collections.abc import Callable
from types import TracebackType
from typing import Any, Self

from kombu import Connection, Exchange, Producer


def exchange_eventos(nome: str) -> Exchange:
    return Exchange(nome, type="topic", durable=True)


class PublicadorRabbit:
    """Publica cada evento com routing key = tipo (ex.: `proposta.aceita`).

    Consumidores escolhem o que ouvir por padrão de routing key (`proposta.*`, `#`...).
    Esse é o desacoplamento entre microsserviços: quem publica não sabe quem consome.
    """

    def __init__(
        self,
        url: str,
        exchange: str,
        apos_publicar: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self._conexao = Connection(url)
        self._exchange = exchange_eventos(exchange)
        self._apos_publicar = apos_publicar
        self._produtor: Producer | None = None

    def __enter__(self) -> Self:
        self._produtor = self._conexao.Producer(serializer="json")
        self._exchange(self._conexao.default_channel).declare()
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._conexao.release()

    def publicar(self, tipo: str, mensagem: dict[str, Any]) -> None:
        assert self._produtor is not None, "use como context manager"  # noqa: S101
        self._produtor.publish(
            mensagem,
            exchange=self._exchange,
            routing_key=tipo,
            delivery_mode=2,  # persistente: sobrevive a restart do broker
            message_id=mensagem["evento_id"],
            retry=True,
            retry_policy={"max_retries": 3, "interval_start": 0.2, "interval_step": 0.5},
        )
        if self._apos_publicar is not None:
            self._apos_publicar(tipo, mensagem)

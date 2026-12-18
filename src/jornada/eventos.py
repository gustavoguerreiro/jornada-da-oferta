"""Eventos de domínio com Transactional Outbox.

Gravação: `registrar_evento` adiciona o evento na sessão. Ele é persistido no mesmo
COMMIT da mudança de estado (atomicidade).

Publicação: `publicar_pendentes` (chamado periodicamente pelo Celery beat) busca os
eventos não publicados com `FOR UPDATE SKIP LOCKED`. Vários relays podem rodar em
paralelo sem publicar o mesmo evento duas vezes e sem ficar esperando um pelo outro.

A garantia é at-least-once: se o processo cair depois de publicar e antes do commit, o
evento sai de novo. Por isso os consumidores são idempotentes (deduplicam por evento_id).
"""

import logging
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jornada.modelos import EventoOutbox

logger = logging.getLogger(__name__)


class Publicador(Protocol):
    def publicar(self, tipo: str, mensagem: dict[str, Any]) -> None: ...


def registrar_evento(sessao: AsyncSession, tipo: str, payload: dict[str, Any]) -> EventoOutbox:
    evento = EventoOutbox(tipo=tipo, payload=_serializavel(payload))
    sessao.add(evento)
    return evento


def montar_mensagem(evento: EventoOutbox) -> dict[str, Any]:
    return {
        "evento_id": str(evento.evento_id),
        "tipo": evento.tipo,
        "ocorrido_em": evento.criado_em.isoformat(),
        "dados": evento.payload,
    }


async def publicar_pendentes(
    sessoes: async_sessionmaker[AsyncSession], publicador: Publicador, lote: int = 100
) -> int:
    async with sessoes() as sessao, sessao.begin():
        eventos = (
            await sessao.scalars(
                select(EventoOutbox)
                .where(EventoOutbox.publicado_em.is_(None))
                .order_by(EventoOutbox.id)
                .limit(lote)
                .with_for_update(skip_locked=True)
            )
        ).all()

        publicados = 0
        for evento in eventos:
            try:
                publicador.publicar(evento.tipo, montar_mensagem(evento))
            except Exception:
                # Para no primeiro erro para preservar a ordem dos eventos. Os que já
                # foram publicados neste lote são marcados no commit abaixo.
                logger.exception("Falha ao publicar evento %s", evento.id)
                evento.tentativas += 1
                break
            evento.publicado_em = datetime.now(UTC)
            publicados += 1
        return publicados


def _serializavel(valor: Any) -> Any:
    """Converte UUID/Decimal/datetime em tipos aceitos pelo JSONB."""
    if isinstance(valor, dict):
        return {str(k): _serializavel(v) for k, v in valor.items()}
    if isinstance(valor, list | tuple):
        return [_serializavel(v) for v in valor]
    if isinstance(valor, str | int | float | bool) or valor is None:
        return valor
    return str(valor)

"""Regras do serviço de notificações: quem avisar, e com qual mensagem, a cada evento."""

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from jornada.modelos import Notificacao

Destinatario = tuple[str, str]  # (tipo, id)
Regra = Callable[[dict[str, Any]], list[tuple[Destinatario, str]]]


def _oferta_aberta(d: dict[str, Any]) -> list[tuple[Destinatario, str]]:
    return [
        (
            ("gerador", d["gerador_id"]),
            f"Sua oferta de {d['material']} está aberta para propostas em {d['cidade']}/{d['uf']}.",
        )
    ]


def _oferta_rejeitada(d: dict[str, Any]) -> list[tuple[Destinatario, str]]:
    return [(("gerador", d["gerador_id"]), f"Sua oferta foi rejeitada: {d['motivo']}")]


def _matching(d: dict[str, Any]) -> list[tuple[Destinatario, str]]:
    msg = f"Nova oferta compatível: {d['quantidade_kg']} kg de {d['material']}."
    return [(("comprador", c), msg) for c in d["compradores"]]


def _proposta_recebida(d: dict[str, Any]) -> list[tuple[Destinatario, str]]:
    return [(("gerador", d["gerador_id"]), f"Você recebeu uma proposta de R$ {d['preco_kg']}/kg.")]


def _proposta_aceita(d: dict[str, Any]) -> list[tuple[Destinatario, str]]:
    avisos: list[tuple[Destinatario, str]] = [
        (
            ("comprador", d["comprador_id"]),
            f"Sua proposta foi aceita! {d['quantidade_kg']} kg a R$ {d['preco_kg']}/kg.",
        )
    ]
    avisos += [
        (("comprador", c), "A oferta foi fechada com outro comprador.")
        for c in d["compradores_recusados"]
    ]
    return avisos


def _coleta_agendada(d: dict[str, Any]) -> list[tuple[Destinatario, str]]:
    avisos: list[tuple[Destinatario, str]] = [
        (
            ("comprador", d["comprador_id"]),
            f"Coleta agendada para {d['data_prevista']}: {len(d['ofertas'])} parada(s), "
            f"{d['distancia_km']} km.",
        )
    ]
    avisos += [
        (("gerador", g), f"Coleta do seu resíduo agendada para {d['data_prevista']}.")
        for g in d["geradores"]
    ]
    return avisos


def _mtr_emitido(d: dict[str, Any]) -> list[tuple[Destinatario, str]]:
    return [(("comprador", d["comprador_id"]), f"MTR {d['numero_mtr']} emitido para a coleta.")]


def _coleta_concluida(d: dict[str, Any]) -> list[tuple[Destinatario, str]]:
    return [
        (("gerador", g), "Coleta concluída. Obrigado por destinar corretamente!")
        for g in d["geradores"]
    ]


REGRAS: dict[str, Regra] = {
    "oferta.aberta": _oferta_aberta,
    "oferta.rejeitada": _oferta_rejeitada,
    "matching.concluido": _matching,
    "proposta.recebida": _proposta_recebida,
    "proposta.aceita": _proposta_aceita,
    "coleta.agendada": _coleta_agendada,
    "coleta.mtr_emitido": _mtr_emitido,
    "coleta.concluida": _coleta_concluida,
}


async def processar_evento(sessao: AsyncSession, mensagem: dict[str, Any]) -> int:
    """Grava as notificações do evento. Retorna quantas foram criadas.

    Idempotente: o RabbitMQ entrega at-least-once, então o mesmo evento pode chegar duas
    vezes. O UNIQUE (evento_id, destinatario_id) + ON CONFLICT DO NOTHING garante uma
    notificação por pessoa.
    """
    regra = REGRAS.get(mensagem["tipo"])
    if regra is None:
        return 0
    avisos = regra(mensagem["dados"])
    if not avisos:
        return 0

    valores = [
        {
            "evento_id": uuid.UUID(mensagem["evento_id"]),
            "destinatario_tipo": tipo,
            "destinatario_id": uuid.UUID(str(dest_id)),
            "tipo_evento": mensagem["tipo"],
            "mensagem": texto[:500],
        }
        for (tipo, dest_id), texto in avisos
    ]
    async with sessao.begin():
        resultado = await sessao.execute(
            insert(Notificacao)
            .values(valores)
            .on_conflict_do_nothing(constraint="uq_notificacoes_evento_dest")
            .returning(Notificacao.id)
        )
        return len(resultado.all())


async def listar_notificacoes(
    sessao: AsyncSession, destinatario_id: uuid.UUID, limite: int = 50
) -> list[Notificacao]:
    return list(
        await sessao.scalars(
            select(Notificacao)
            .where(Notificacao.destinatario_id == destinatario_id)
            .order_by(Notificacao.id.desc())
            .limit(limite)
        )
    )

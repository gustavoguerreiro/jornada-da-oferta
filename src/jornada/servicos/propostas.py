"""Propostas de compra e o aceite: o coração transacional da jornada."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from jornada.dominio import (
    Conflito,
    ErroDominio,
    NaoEncontrado,
    StatusOferta,
    StatusProposta,
    validar_transicao,
)
from jornada.eventos import registrar_evento
from jornada.modelos import Comprador, Oferta, Proposta


async def criar_proposta(
    sessao: AsyncSession, oferta_id: uuid.UUID, comprador_id: uuid.UUID, preco_kg: Decimal
) -> Proposta:
    try:
        async with sessao.begin():
            # FOR SHARE: impede que a oferta seja aceita/cancelada enquanto a proposta entra,
            # mas permite várias propostas simultâneas na mesma oferta.
            oferta = await sessao.scalar(
                select(Oferta).where(Oferta.id == oferta_id).with_for_update(read=True)
            )
            if oferta is None:
                raise NaoEncontrado("Oferta não encontrada.")
            if oferta.status != StatusOferta.ABERTA:
                raise Conflito(f"Oferta não está aberta para propostas (status {oferta.status}).")
            if oferta.expira_em <= datetime.now(UTC):
                raise Conflito("Oferta expirada.")

            comprador = await sessao.get(Comprador, comprador_id)
            if comprador is None or not comprador.ativo:
                raise NaoEncontrado("Comprador não encontrado ou inativo.")
            if oferta.material.value not in comprador.materiais_aceitos:
                raise ErroDominio("Comprador não trabalha com este material.")

            proposta = Proposta(oferta_id=oferta_id, comprador_id=comprador_id, preco_kg=preco_kg)
            if proposta.preco_kg < oferta.preco_minimo_kg:
                raise ErroDominio(
                    f"Preço abaixo do mínimo da oferta (R$ {oferta.preco_minimo_kg}/kg)."
                )
            sessao.add(proposta)
            await sessao.flush()
            registrar_evento(
                sessao,
                "proposta.recebida",
                {
                    "proposta_id": proposta.id,
                    "oferta_id": oferta.id,
                    "gerador_id": oferta.gerador_id,
                    "comprador_id": comprador_id,
                    "preco_kg": proposta.preco_kg,
                },
            )
    except IntegrityError as exc:
        # uq_propostas_oferta_comprador: o banco é a fonte da verdade contra corrida.
        raise Conflito("Este comprador já fez proposta para esta oferta.") from exc
    return proposta


async def listar_propostas(sessao: AsyncSession, oferta_id: uuid.UUID) -> list[Proposta]:
    return list(
        await sessao.scalars(
            select(Proposta)
            .where(Proposta.oferta_id == oferta_id)
            .order_by(Proposta.preco_kg.desc(), Proposta.criado_em)
        )
    )


async def aceitar_proposta(
    sessao: AsyncSession, oferta_id: uuid.UUID, proposta_id: uuid.UUID
) -> Proposta:
    """Aceita uma proposta e recusa as demais, atomicamente.

    Concorrência: duas pessoas clicando em "aceitar" (na mesma proposta ou em propostas
    diferentes) ao mesmo tempo.
    - `SELECT ... FOR UPDATE` na oferta serializa os aceites: o segundo espera o primeiro
      terminar e, ao ler a linha, já a encontra ACEITA, então recebe 409.
    - Como defesa em profundidade, o índice único parcial
      `uq_propostas_uma_aceita_por_oferta` impede duas propostas ACEITAS, mesmo com bug.
    - O evento entra no outbox na mesma transação: ou tudo acontece, ou nada.
    """
    async with sessao.begin():
        oferta = await sessao.scalar(select(Oferta).where(Oferta.id == oferta_id).with_for_update())
        if oferta is None:
            raise NaoEncontrado("Oferta não encontrada.")
        validar_transicao(oferta.status, StatusOferta.ACEITA)

        proposta = await sessao.scalar(
            select(Proposta)
            .where(Proposta.id == proposta_id, Proposta.oferta_id == oferta_id)
            .with_for_update()
        )
        if proposta is None:
            raise NaoEncontrado("Proposta não encontrada para esta oferta.")
        if proposta.status != StatusProposta.PENDENTE:
            raise Conflito(f"Proposta não está pendente (status {proposta.status}).")

        agora = func.now()
        recusadas = (
            await sessao.scalars(
                update(Proposta)
                .where(
                    Proposta.oferta_id == oferta_id,
                    Proposta.id != proposta_id,
                    Proposta.status == StatusProposta.PENDENTE,
                )
                .values(status=StatusProposta.RECUSADA, decidida_em=agora)
                .returning(Proposta.comprador_id)
            )
        ).all()

        proposta.status = StatusProposta.ACEITA
        proposta.decidida_em = datetime.now(UTC)
        oferta.status = StatusOferta.ACEITA
        oferta.proposta_aceita_id = proposta.id

        registrar_evento(
            sessao,
            "proposta.aceita",
            {
                "oferta_id": oferta.id,
                "proposta_id": proposta.id,
                "gerador_id": oferta.gerador_id,
                "comprador_id": proposta.comprador_id,
                "preco_kg": proposta.preco_kg,
                "quantidade_kg": oferta.quantidade_kg,
                "compradores_recusados": list(recusadas),
            },
        )
    return proposta

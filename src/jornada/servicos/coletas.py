"""Planejamento de coletas (rotas), emissão de MTR e conclusão."""

import logging
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jornada.algoritmos.geo import Ponto
from jornada.algoritmos.rotas import CargaExcedeCapacidade, Parada, planejar_rotas
from jornada.dominio import (
    Conflito,
    ErroDominio,
    NaoEncontrado,
    StatusColeta,
    StatusOferta,
    StatusProposta,
    validar_transicao,
)
from jornada.eventos import registrar_evento
from jornada.integracoes.parceiros import ServicoMtr
from jornada.modelos import Coleta, Comprador, Oferta, Proposta

logger = logging.getLogger(__name__)


async def planejar_coletas(
    sessao: AsyncSession,
    comprador_id: uuid.UUID,
    capacidade_caminhao_kg: Decimal,
    data_prevista: date,
) -> tuple[list[Coleta], list[uuid.UUID]]:
    """Agrupa as ofertas aceitas do comprador em rotas de caminhão.

    Retorna (coletas criadas, ofertas que ficaram de fora por falta de coordenadas).
    """
    async with sessao.begin():
        comprador = await sessao.get(Comprador, comprador_id)
        if comprador is None:
            raise NaoEncontrado("Comprador não encontrado.")

        # Trava as ofertas: um planejamento concorrente do mesmo comprador espera este.
        ofertas = list(
            await sessao.scalars(
                select(Oferta)
                .join(Proposta, Proposta.id == Oferta.proposta_aceita_id)
                .where(
                    Proposta.comprador_id == comprador_id,
                    Proposta.status == StatusProposta.ACEITA,
                    Oferta.status == StatusOferta.ACEITA,
                    Oferta.coleta_id.is_(None),
                )
                .order_by(Oferta.id)
                .with_for_update(of=Oferta)
            )
        )
        if not ofertas:
            raise ErroDominio("Não há ofertas aceitas aguardando coleta para este comprador.")

        com_local = [o for o in ofertas if o.latitude is not None and o.longitude is not None]
        sem_local = [o.id for o in ofertas if o.latitude is None or o.longitude is None]
        por_id = {o.id: o for o in com_local}

        try:
            rotas = planejar_rotas(
                deposito=Ponto(comprador.latitude, comprador.longitude),
                paradas=[
                    Parada(o.id, Ponto(o.latitude, o.longitude), float(o.quantidade_kg))  # type: ignore[arg-type]
                    for o in com_local
                ],
                capacidade_kg=float(capacidade_caminhao_kg),
            )
        except CargaExcedeCapacidade as exc:
            raise ErroDominio(str(exc)) from exc

        coletas: list[Coleta] = []
        for rota in rotas:
            coleta = Coleta(
                comprador_id=comprador_id,
                data_prevista=data_prevista,
                capacidade_caminhao_kg=capacidade_caminhao_kg,
                carga_total_kg=sum((por_id[i].quantidade_kg for i in rota.paradas), Decimal(0)),
                distancia_total_km=rota.distancia_km,
                rota=[str(i) for i in rota.paradas],
                status=StatusColeta.AGENDADA,
            )
            sessao.add(coleta)
            await sessao.flush()
            for oferta_id in rota.paradas:
                oferta = por_id[oferta_id]
                validar_transicao(oferta.status, StatusOferta.COLETA_AGENDADA)
                oferta.status = StatusOferta.COLETA_AGENDADA
                oferta.coleta_id = coleta.id
            registrar_evento(
                sessao,
                "coleta.agendada",
                {
                    "coleta_id": coleta.id,
                    "comprador_id": comprador_id,
                    "data_prevista": data_prevista,
                    "ofertas": list(rota.paradas),
                    "geradores": sorted({str(por_id[i].gerador_id) for i in rota.paradas}),
                    "distancia_km": rota.distancia_km,
                },
            )
            coletas.append(coleta)
    return coletas, sem_local


async def obter_coleta(sessao: AsyncSession, coleta_id: uuid.UUID) -> Coleta:
    coleta = await sessao.get(Coleta, coleta_id)
    if coleta is None:
        raise NaoEncontrado("Coleta não encontrada.")
    return coleta


async def emitir_mtr(
    sessoes: async_sessionmaker[AsyncSession], coleta_id: uuid.UUID, mtr: ServicoMtr
) -> str | None:
    """Emite o MTR no parceiro e grava o número. Idempotente em todas as pontas:
    - se a coleta já tem MTR, não chama o parceiro;
    - a chamada ao parceiro usa Idempotency-Key = id da coleta;
    - a gravação confere o estado de novo sob lock.
    """
    async with sessoes() as sessao:
        coleta = await sessao.get(Coleta, coleta_id)
        if coleta is None:
            raise NaoEncontrado("Coleta não encontrada.")
        if coleta.numero_mtr is not None:
            return coleta.numero_mtr
        ofertas = list(await sessao.scalars(select(Oferta).where(Oferta.coleta_id == coleta_id)))
        dados = {
            "coleta_id": str(coleta.id),
            "transportador_destinador_id": str(coleta.comprador_id),
            "data_prevista": coleta.data_prevista.isoformat(),
            "residuos": [
                {
                    "oferta_id": str(o.id),
                    "gerador_id": str(o.gerador_id),
                    "material": o.material.value,
                    "quantidade_kg": str(o.quantidade_kg),
                }
                for o in ofertas
            ],
        }

    numero = await mtr.emitir(str(coleta_id), dados)  # fora da transação, de propósito

    async with sessoes() as sessao, sessao.begin():
        coleta = await sessao.get(Coleta, coleta_id, with_for_update=True)
        if coleta is None:  # pragma: no cover - removida entre as duas leituras
            raise NaoEncontrado("Coleta não encontrada.")
        if coleta.numero_mtr is not None:
            return coleta.numero_mtr
        coleta.numero_mtr = numero
        coleta.status = StatusColeta.MTR_EMITIDO
        registrar_evento(
            sessao,
            "coleta.mtr_emitido",
            {"coleta_id": coleta.id, "comprador_id": coleta.comprador_id, "numero_mtr": numero},
        )
    return numero


async def concluir_coleta(sessao: AsyncSession, coleta_id: uuid.UUID) -> Coleta:
    async with sessao.begin():
        coleta = await sessao.get(Coleta, coleta_id, with_for_update=True)
        if coleta is None:
            raise NaoEncontrado("Coleta não encontrada.")
        if coleta.status != StatusColeta.MTR_EMITIDO:
            raise Conflito("A coleta só pode ser concluída depois da emissão do MTR.")
        ofertas = list(
            await sessao.scalars(
                select(Oferta).where(Oferta.coleta_id == coleta_id).with_for_update()
            )
        )
        for oferta in ofertas:
            validar_transicao(oferta.status, StatusOferta.CONCLUIDA)
            oferta.status = StatusOferta.CONCLUIDA
        coleta.status = StatusColeta.CONCLUIDA
        registrar_evento(
            sessao,
            "coleta.concluida",
            {
                "coleta_id": coleta.id,
                "comprador_id": coleta.comprador_id,
                "ofertas": [o.id for o in ofertas],
                "geradores": sorted({str(o.gerador_id) for o in ofertas}),
            },
        )
    return coleta

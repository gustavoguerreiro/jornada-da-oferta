"""Corridas de verdade contra o Postgres: o banco precisa garantir as invariantes."""

import asyncio
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select, update

from jornada.dominio import Conflito, NaoEncontrado, StatusProposta
from jornada.eventos import publicar_pendentes
from jornada.modelos import EventoOutbox, Proposta
from jornada.recursos import Recursos
from jornada.servicos.propostas import aceitar_proposta, criar_proposta
from tests.conftest import mockar_cep, mockar_cotacao
from tests.integracao.apoio import PublicadorMemoria, criar_oferta_aberta

pytestmark = pytest.mark.integracao


@pytest.fixture
async def oferta_com_propostas(
    cliente: httpx.AsyncClient,
    recursos: Recursos,
    api_externa: respx.MockRouter,
    novo_gerador: Any,
    novo_comprador: Any,
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    mockar_cep(api_externa)
    mockar_cotacao(api_externa)
    gerador = await novo_gerador()
    oferta = await criar_oferta_aberta(cliente, recursos, gerador["id"])
    oferta_id = uuid.UUID(oferta["id"])
    propostas = []
    for i in range(5):
        comprador = await novo_comprador(nome=f"C{i}")
        async with recursos.sessoes() as sessao:
            p = await criar_proposta(sessao, oferta_id, uuid.UUID(comprador["id"]), Decimal("0.9"))
        propostas.append(p.id)
    return oferta_id, propostas


async def _tentar_aceitar(recursos: Recursos, oferta_id: uuid.UUID, proposta_id: uuid.UUID) -> str:
    async with recursos.sessoes() as sessao:
        try:
            await aceitar_proposta(sessao, oferta_id, proposta_id)
        except Conflito:
            return "conflito"
    return "aceita"


async def test_aceites_simultaneos_so_um_vence(
    recursos: Recursos, oferta_com_propostas: tuple[uuid.UUID, list[uuid.UUID]]
) -> None:
    oferta_id, propostas = oferta_com_propostas
    # 5 aceites, cada um em propostas diferentes, disparados ao mesmo tempo (5 conexões)
    resultados = await asyncio.gather(*(_tentar_aceitar(recursos, oferta_id, p) for p in propostas))
    assert sorted(resultados) == ["aceita"] + ["conflito"] * 4

    async with recursos.sessoes() as sessao:
        status = list(
            await sessao.scalars(select(Proposta.status).where(Proposta.oferta_id == oferta_id))
        )
        eventos = list(
            await sessao.scalars(select(EventoOutbox).where(EventoOutbox.tipo == "proposta.aceita"))
        )
    assert status.count(StatusProposta.ACEITA) == 1
    assert status.count(StatusProposta.RECUSADA) == 4
    assert len(eventos) == 1  # rollback dos perdedores não deixou evento órfão


async def test_mesmo_aceite_duas_vezes_simultaneamente(
    recursos: Recursos, oferta_com_propostas: tuple[uuid.UUID, list[uuid.UUID]]
) -> None:
    oferta_id, propostas = oferta_com_propostas
    resultados = await asyncio.gather(
        *(_tentar_aceitar(recursos, oferta_id, propostas[0]) for _ in range(3))
    )
    assert sorted(resultados) == ["aceita", "conflito", "conflito"]


async def test_indice_unico_parcial_barra_duas_aceitas_mesmo_com_bug(
    recursos: Recursos, oferta_com_propostas: tuple[uuid.UUID, list[uuid.UUID]]
) -> None:
    """Defesa em profundidade: mesmo pulando a regra da aplicação, o banco recusa."""
    from sqlalchemy.exc import IntegrityError

    _, propostas = oferta_com_propostas
    async with recursos.sessoes() as sessao:
        with pytest.raises(IntegrityError, match="uq_propostas_uma_aceita_por_oferta"):
            async with sessao.begin():
                await sessao.execute(
                    update(Proposta)
                    .where(Proposta.id.in_(propostas[:2]))
                    .values(status=StatusProposta.ACEITA)
                )


async def test_aceitar_proposta_de_outra_oferta(
    recursos: Recursos, oferta_com_propostas: tuple[uuid.UUID, list[uuid.UUID]]
) -> None:
    oferta_id, _ = oferta_com_propostas
    async with recursos.sessoes() as sessao:
        with pytest.raises(NaoEncontrado):
            await aceitar_proposta(sessao, oferta_id, uuid.uuid4())
    async with recursos.sessoes() as sessao:
        with pytest.raises(NaoEncontrado):
            await aceitar_proposta(sessao, uuid.uuid4(), uuid.uuid4())


async def test_relays_concorrentes_nao_publicam_duas_vezes(
    recursos: Recursos, oferta_com_propostas: tuple[uuid.UUID, list[uuid.UUID]]
) -> None:
    """FOR UPDATE SKIP LOCKED: dois relays em paralelo dividem o trabalho sem duplicar."""
    pubs = [PublicadorMemoria(), PublicadorMemoria()]
    await asyncio.gather(*(publicar_pendentes(recursos.sessoes, p, lote=1000) for p in pubs))
    ids = [m["evento_id"] for p in pubs for m in p.mensagens]
    assert len(ids) == len(set(ids)) > 0


async def test_relay_para_no_erro_e_retoma_depois(
    recursos: Recursos, oferta_com_propostas: tuple[uuid.UUID, list[uuid.UUID]]
) -> None:
    falho = PublicadorMemoria(falhar_em=2)
    assert await publicar_pendentes(recursos.sessoes, falho) == 2
    async with recursos.sessoes() as sessao:
        tentativas = await sessao.scalar(
            select(EventoOutbox.tentativas)
            .where(EventoOutbox.publicado_em.is_(None))
            .order_by(EventoOutbox.id)
            .limit(1)
        )
    assert tentativas == 1

    ok = PublicadorMemoria()
    publicados = await publicar_pendentes(recursos.sessoes, ok)
    assert publicados > 0
    assert {m["evento_id"] for m in falho.mensagens}.isdisjoint(
        m["evento_id"] for m in ok.mensagens
    )

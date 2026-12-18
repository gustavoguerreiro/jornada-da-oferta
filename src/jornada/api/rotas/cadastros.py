"""Rotas de geradores e compradores."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from jornada.api.dependencias import SessaoDep
from jornada.esquemas import (
    CompradorCriar,
    CompradorSaida,
    Erro,
    GeradorCriar,
    GeradorSaida,
    NotificacaoSaida,
)
from jornada.servicos import cadastros
from jornada.servicos.notificacoes import listar_notificacoes

router = APIRouter(tags=["cadastros"])


@router.post(
    "/geradores",
    status_code=status.HTTP_201_CREATED,
    response_model=GeradorSaida,
    responses={409: {"model": Erro}},
)
async def criar_gerador(dados: GeradorCriar, sessao: SessaoDep) -> GeradorSaida:
    return GeradorSaida.model_validate(await cadastros.criar_gerador(sessao, dados))


@router.post(
    "/compradores",
    status_code=status.HTTP_201_CREATED,
    response_model=CompradorSaida,
    responses={409: {"model": Erro}},
)
async def criar_comprador(dados: CompradorCriar, sessao: SessaoDep) -> CompradorSaida:
    return CompradorSaida.model_validate(await cadastros.criar_comprador(sessao, dados))


@router.get(
    "/compradores/{comprador_id}", response_model=CompradorSaida, responses={404: {"model": Erro}}
)
async def obter_comprador(comprador_id: uuid.UUID, sessao: SessaoDep) -> CompradorSaida:
    return CompradorSaida.model_validate(await cadastros.obter_comprador(sessao, comprador_id))


@router.get(
    "/notificacoes/{destinatario_id}",
    response_model=list[NotificacaoSaida],
    tags=["notificações"],
    summary="Notificações de um gerador ou comprador (gravadas pelo serviço de notificações)",
)
async def notificacoes(
    destinatario_id: uuid.UUID,
    sessao: SessaoDep,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[NotificacaoSaida]:
    itens = await listar_notificacoes(sessao, destinatario_id, limite)
    return [NotificacaoSaida.model_validate(n) for n in itens]

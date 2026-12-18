"""Rotas de ofertas e propostas."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, status
from fastapi.responses import JSONResponse

from jornada.api.dependencias import RecursosDep, SessaoDep, executar_idempotente
from jornada.dominio import Material, StatusOferta
from jornada.esquemas import (
    Erro,
    OfertaCriar,
    OfertaSaida,
    PaginaOfertas,
    PropostaCriar,
    PropostaSaida,
    SugestaoSaida,
)
from jornada.servicos import ofertas as servico_ofertas
from jornada.servicos import propostas as servico_propostas

router = APIRouter(prefix="/ofertas", tags=["ofertas"])

ChaveIdempotencia = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key", max_length=100, description="Evita efeito duplicado em retries."
    ),
]
ERROS: dict[int | str, dict[str, Any]] = {
    404: {"model": Erro},
    409: {"model": Erro},
    422: {"model": Erro},
}


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=OfertaSaida,
    responses=ERROS,
    summary="Publica uma oferta (o enriquecimento e o matching rodam de forma assíncrona)",
)
async def criar_oferta(
    dados: OfertaCriar,
    sessao: SessaoDep,
    recursos: RecursosDep,
    idempotency_key: ChaveIdempotencia = None,
) -> JSONResponse:
    async def executar() -> OfertaSaida:
        oferta = await servico_ofertas.criar_oferta(
            sessao, dados, recursos.config.dias_validade_oferta
        )
        return OfertaSaida.model_validate(oferta)

    return await executar_idempotente(
        recursos,
        "criar_oferta",
        idempotency_key,
        dados.model_dump(mode="json"),
        executar,
        status.HTTP_202_ACCEPTED,
    )


@router.get("", response_model=PaginaOfertas)
async def listar_ofertas(
    sessao: SessaoDep,
    status_oferta: Annotated[StatusOferta | None, Query(alias="status")] = None,
    material: Material | None = None,
    gerador_id: uuid.UUID | None = None,
    limite: Annotated[int, Query(ge=1, le=100)] = 20,
    deslocamento: Annotated[int, Query(ge=0)] = 0,
) -> PaginaOfertas:
    itens, total = await servico_ofertas.listar_ofertas(
        sessao,
        status=status_oferta,
        material=material,
        gerador_id=gerador_id,
        limite=limite,
        deslocamento=deslocamento,
    )
    return PaginaOfertas(
        itens=[OfertaSaida.model_validate(o) for o in itens],
        total=total,
        limite=limite,
        deslocamento=deslocamento,
    )


@router.get("/{oferta_id}", response_model=OfertaSaida, responses=ERROS)
async def obter_oferta(oferta_id: uuid.UUID, sessao: SessaoDep) -> OfertaSaida:
    return OfertaSaida.model_validate(await servico_ofertas.obter_oferta(sessao, oferta_id))


@router.get("/{oferta_id}/sugestoes", response_model=list[SugestaoSaida], responses=ERROS)
async def listar_sugestoes(oferta_id: uuid.UUID, sessao: SessaoDep) -> list[SugestaoSaida]:
    sugestoes = await servico_ofertas.listar_sugestoes(sessao, oferta_id)
    return [SugestaoSaida.model_validate(s) for s in sugestoes]


@router.post("/{oferta_id}/cancelar", response_model=OfertaSaida, responses=ERROS)
async def cancelar_oferta(oferta_id: uuid.UUID, sessao: SessaoDep) -> OfertaSaida:
    return OfertaSaida.model_validate(await servico_ofertas.cancelar_oferta(sessao, oferta_id))


@router.post(
    "/{oferta_id}/propostas",
    status_code=status.HTTP_201_CREATED,
    response_model=PropostaSaida,
    responses={**ERROS, 429: {"model": Erro}},
)
async def criar_proposta(
    oferta_id: uuid.UUID, dados: PropostaCriar, sessao: SessaoDep, recursos: RecursosDep
) -> PropostaSaida:
    await recursos.limitador.verificar(
        f"propostas:{dados.comprador_id}", recursos.config.limite_propostas_por_minuto, 60
    )
    proposta = await servico_propostas.criar_proposta(
        sessao, oferta_id, dados.comprador_id, dados.preco_kg
    )
    return PropostaSaida.model_validate(proposta)


@router.get("/{oferta_id}/propostas", response_model=list[PropostaSaida])
async def listar_propostas(oferta_id: uuid.UUID, sessao: SessaoDep) -> list[PropostaSaida]:
    propostas = await servico_propostas.listar_propostas(sessao, oferta_id)
    return [PropostaSaida.model_validate(p) for p in propostas]


@router.post(
    "/{oferta_id}/propostas/{proposta_id}/aceitar",
    response_model=PropostaSaida,
    responses=ERROS,
    summary="Aceita uma proposta e recusa as demais (transação com lock pessimista)",
)
async def aceitar_proposta(
    oferta_id: uuid.UUID,
    proposta_id: uuid.UUID,
    sessao: SessaoDep,
    recursos: RecursosDep,
    idempotency_key: ChaveIdempotencia = None,
) -> JSONResponse:
    async def executar() -> PropostaSaida:
        proposta = await servico_propostas.aceitar_proposta(sessao, oferta_id, proposta_id)
        return PropostaSaida.model_validate(proposta)

    return await executar_idempotente(
        recursos,
        "aceitar_proposta",
        idempotency_key,
        {"oferta_id": str(oferta_id), "proposta_id": str(proposta_id)},
        executar,
        status.HTTP_200_OK,
    )

"""Rotas de coletas."""

import uuid
from typing import Any

from fastapi import APIRouter, status

from jornada.api.dependencias import SessaoDep
from jornada.esquemas import ColetaSaida, Erro, PlanejamentoSaida, PlanejarColetas
from jornada.servicos import coletas as servico_coletas

router = APIRouter(prefix="/coletas", tags=["coletas"])
ERROS: dict[int | str, dict[str, Any]] = {
    404: {"model": Erro},
    409: {"model": Erro},
    422: {"model": Erro},
}


@router.post(
    "/planejar",
    status_code=status.HTTP_201_CREATED,
    response_model=PlanejamentoSaida,
    responses=ERROS,
    summary="Agrupa as ofertas aceitas do comprador em rotas (Clarke-Wright + 2-opt)",
)
async def planejar(dados: PlanejarColetas, sessao: SessaoDep) -> PlanejamentoSaida:
    coletas, sem_coordenadas = await servico_coletas.planejar_coletas(
        sessao, dados.comprador_id, dados.capacidade_caminhao_kg, dados.data_prevista
    )
    return PlanejamentoSaida(
        coletas=[ColetaSaida.model_validate(c) for c in coletas],
        ofertas_sem_coordenadas=sem_coordenadas,
    )


@router.get("/{coleta_id}", response_model=ColetaSaida, responses=ERROS)
async def obter(coleta_id: uuid.UUID, sessao: SessaoDep) -> ColetaSaida:
    return ColetaSaida.model_validate(await servico_coletas.obter_coleta(sessao, coleta_id))


@router.post("/{coleta_id}/concluir", response_model=ColetaSaida, responses=ERROS)
async def concluir(coleta_id: uuid.UUID, sessao: SessaoDep) -> ColetaSaida:
    return ColetaSaida.model_validate(await servico_coletas.concluir_coleta(sessao, coleta_id))

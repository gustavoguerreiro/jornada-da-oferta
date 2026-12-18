import uuid

import pytest

from jornada.dominio import (
    TRANSICOES_OFERTA,
    StatusOferta,
    TransicaoInvalida,
    validar_transicao,
)
from jornada.eventos import _serializavel
from jornada.servicos.notificacoes import REGRAS


@pytest.mark.parametrize(
    ("origem", "destino"),
    [
        (StatusOferta.PENDENTE_ENRIQUECIMENTO, StatusOferta.ABERTA),
        (StatusOferta.ABERTA, StatusOferta.ACEITA),
        (StatusOferta.ACEITA, StatusOferta.COLETA_AGENDADA),
        (StatusOferta.COLETA_AGENDADA, StatusOferta.CONCLUIDA),
        (StatusOferta.ABERTA, StatusOferta.CANCELADA),
    ],
)
def test_transicoes_validas(origem: StatusOferta, destino: StatusOferta) -> None:
    validar_transicao(origem, destino)


@pytest.mark.parametrize(
    ("origem", "destino"),
    [
        (StatusOferta.PENDENTE_ENRIQUECIMENTO, StatusOferta.ACEITA),
        (StatusOferta.ACEITA, StatusOferta.ABERTA),
        (StatusOferta.CONCLUIDA, StatusOferta.CANCELADA),
        (StatusOferta.COLETA_AGENDADA, StatusOferta.CANCELADA),
    ],
)
def test_transicoes_invalidas(origem: StatusOferta, destino: StatusOferta) -> None:
    with pytest.raises(TransicaoInvalida):
        validar_transicao(origem, destino)


def test_todo_status_tem_entrada_na_maquina_de_estados() -> None:
    assert set(TRANSICOES_OFERTA) == set(StatusOferta)


def test_estados_finais() -> None:
    finais = {s for s, destinos in TRANSICOES_OFERTA.items() if not destinos}
    assert finais == {StatusOferta.CONCLUIDA, StatusOferta.CANCELADA, StatusOferta.REJEITADA}


def test_serializacao_de_payload() -> None:
    from decimal import Decimal

    i = uuid.uuid4()
    assert _serializavel({"a": i, "b": [Decimal("1.5"), None, True], "c": (1, 2)}) == {
        "a": str(i),
        "b": ["1.5", None, True],
        "c": [1, 2],
    }


def test_regras_de_notificacao() -> None:
    comprador, outro, gerador = (str(uuid.uuid4()) for _ in range(3))
    avisos = REGRAS["proposta.aceita"](
        {
            "comprador_id": comprador,
            "compradores_recusados": [outro],
            "quantidade_kg": "100",
            "preco_kg": "0.8",
        }
    )
    assert [dest for dest, _ in avisos] == [("comprador", comprador), ("comprador", outro)]
    assert "aceita" in avisos[0][1]

    avisos = REGRAS["coleta.agendada"](
        {
            "comprador_id": comprador,
            "data_prevista": "2026-12-21",
            "ofertas": [1, 2],
            "distancia_km": 12.5,
            "geradores": [gerador],
        }
    )
    assert len(avisos) == 2

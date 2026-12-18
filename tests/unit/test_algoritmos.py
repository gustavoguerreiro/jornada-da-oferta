import itertools
import random
import uuid

import pytest

from jornada.algoritmos.geo import Ponto, caixa_delimitadora, haversine_km
from jornada.algoritmos.matching import Candidato, LoteOfertado, melhores_compradores, pontuar
from jornada.algoritmos.rotas import (
    CargaExcedeCapacidade,
    Parada,
    distancia_percurso,
    dois_opt,
    matriz_distancias,
    planejar_rotas,
)

SP = Ponto(-23.5505, -46.6333)
CAMPINAS = Ponto(-22.9099, -47.0626)
RIO = Ponto(-22.9068, -43.1729)


# ---------------------------------------------------------------- geo
def test_haversine_distancias_conhecidas() -> None:
    assert haversine_km(SP, SP) == 0
    assert haversine_km(SP, CAMPINAS) == pytest.approx(84, abs=3)
    assert haversine_km(SP, RIO) == pytest.approx(357, abs=5)
    assert haversine_km(SP, RIO) == pytest.approx(haversine_km(RIO, SP))


def test_caixa_delimitadora_contem_o_circulo() -> None:
    lat_min, lat_max, lon_min, lon_max = caixa_delimitadora(SP, 100)
    gerador = random.Random(42)
    for _ in range(500):
        p = Ponto(SP.latitude + gerador.uniform(-2, 2), SP.longitude + gerador.uniform(-2, 2))
        if haversine_km(SP, p) <= 100:
            assert lat_min <= p.latitude <= lat_max
            assert lon_min <= p.longitude <= lon_max


def test_caixa_delimitadora_no_polo_nao_divide_por_zero() -> None:
    *_, lon_min, lon_max = caixa_delimitadora(Ponto(90, 0), 10)
    assert (lon_min, lon_max) == (-180, 180)


# ---------------------------------------------------------------- matching
def candidato(**kw: object) -> Candidato:
    base: dict[str, object] = {
        "comprador_id": uuid.uuid4(),
        "materiais_aceitos": frozenset({"PAPELAO"}),
        "local": SP,
        "raio_atuacao_km": 100.0,
        "avaliacao": 4.0,
        "capacidade_disponivel_kg": 10_000.0,
    }
    base.update(kw)
    return Candidato(**base)  # type: ignore[arg-type]


LOTE = LoteOfertado("PAPELAO", 1_000, SP)


@pytest.mark.parametrize(
    ("ajuste", "motivo"),
    [
        ({"materiais_aceitos": frozenset({"VIDRO"})}, "material"),
        ({"capacidade_disponivel_kg": 999.0}, "capacidade"),
        ({"local": RIO}, "fora do raio"),
    ],
)
def test_filtros_eliminatorios(ajuste: dict[str, object], motivo: str) -> None:
    assert pontuar(LOTE, candidato(**ajuste)) is None, motivo


def test_pontuacao_maxima_e_componentes() -> None:
    perfeito = candidato(avaliacao=5.0, capacidade_disponivel_kg=2_000.0)
    sugestao = pontuar(LOTE, perfeito)
    assert sugestao is not None
    assert sugestao.pontuacao == pytest.approx(1.0)
    assert sugestao.distancia_km == 0


def test_sem_coordenadas_usa_proximidade_neutra() -> None:
    lote = LoteOfertado("PAPELAO", 1_000, None)
    sugestao = pontuar(lote, candidato(local=RIO, avaliacao=0.0, capacidade_disponivel_kg=1_000))
    assert sugestao is not None
    assert sugestao.distancia_km is None
    assert sugestao.pontuacao == pytest.approx(0.5 * 0.5 + 0.2 * 0.5)


def test_top_k_ordena_e_corta() -> None:
    perto = candidato(local=SP)
    medio = candidato(local=Ponto(-23.3, -46.6))
    longe = candidato(local=CAMPINAS)
    resultado = melhores_compradores(LOTE, [longe, perto, medio], k=2)
    assert [s.comprador_id for s in resultado] == [perto.comprador_id, medio.comprador_id]


def test_top_k_desempate_deterministico_por_id() -> None:
    ids = sorted(uuid.uuid4() for _ in range(4))
    candidatos = [candidato(comprador_id=i) for i in reversed(ids)]
    resultado = melhores_compradores(LOTE, candidatos, k=4)
    assert [s.comprador_id for s in resultado] == ids


def test_top_k_igual_a_ordenacao_completa() -> None:
    gerador = random.Random(7)
    candidatos = [
        candidato(
            local=Ponto(
                SP.latitude + gerador.uniform(-0.5, 0.5), SP.longitude + gerador.uniform(-0.5, 0.5)
            ),
            avaliacao=gerador.uniform(0, 5),
            capacidade_disponivel_kg=gerador.uniform(500, 5_000),
        )
        for _ in range(300)
    ]
    pontuados = [s for c in candidatos if (s := pontuar(LOTE, c)) is not None]
    esperado = sorted(pontuados, key=lambda s: -s.pontuacao)[:10]
    obtido = melhores_compradores(LOTE, candidatos, k=10)
    assert [s.pontuacao for s in obtido] == [s.pontuacao for s in esperado]


def test_k_zero() -> None:
    assert melhores_compradores(LOTE, [candidato()], k=0) == []


# ---------------------------------------------------------------- rotas
def parada(lat: float, lon: float, carga: float) -> Parada:
    return Parada(uuid.uuid4(), Ponto(lat, lon), carga)


def test_sem_paradas() -> None:
    assert planejar_rotas(SP, [], 1000) == []


def test_capacidade_invalida() -> None:
    with pytest.raises(ValueError, match="positiva"):
        planejar_rotas(SP, [], 0)


def test_parada_maior_que_caminhao() -> None:
    grande = parada(-23.5, -46.6, 5_000)
    with pytest.raises(CargaExcedeCapacidade) as erro:
        planejar_rotas(SP, [grande], 1_000)
    assert erro.value.parada_id == grande.id


def test_junta_paradas_que_cabem_no_caminhao() -> None:
    paradas = [
        parada(-23.40, -46.60, 300),
        parada(-23.41, -46.61, 300),
        parada(-23.42, -46.62, 300),
    ]
    rotas = planejar_rotas(SP, paradas, 1_000)
    assert len(rotas) == 1
    assert rotas[0].carga_kg == 900
    assert set(rotas[0].paradas) == {p.id for p in paradas}


def test_divide_quando_excede_capacidade() -> None:
    paradas = [
        parada(-23.40, -46.60, 600),
        parada(-23.41, -46.61, 600),
        parada(-23.42, -46.62, 600),
    ]
    rotas = planejar_rotas(SP, paradas, 1_000)
    assert len(rotas) == 3  # duas de 600 não cabem juntas


def test_propriedades_em_instancias_aleatorias() -> None:
    """Toda parada visitada exatamente uma vez e nenhuma rota acima da capacidade."""
    gerador = random.Random(2026)
    for _ in range(20):
        paradas = [
            parada(
                SP.latitude + gerador.uniform(-0.3, 0.3),
                SP.longitude + gerador.uniform(-0.3, 0.3),
                gerador.uniform(50, 800),
            )
            for _ in range(gerador.randint(1, 25))
        ]
        rotas = planejar_rotas(SP, paradas, 1_000)
        visitadas = [pid for r in rotas for pid in r.paradas]
        assert sorted(visitadas) == sorted(p.id for p in paradas)
        assert all(r.carga_kg <= 1_000 + 1e-9 for r in rotas)


def test_qualidade_proxima_do_otimo_em_instancias_pequenas() -> None:
    """Sem restrição de capacidade vira um TSP: comparamos com força bruta (n=7)."""
    gerador = random.Random(1)
    for _ in range(5):
        paradas = [
            parada(
                SP.latitude + gerador.uniform(-0.2, 0.2),
                SP.longitude + gerador.uniform(-0.2, 0.2),
                1,
            )
            for _ in range(7)
        ]
        rotas = planejar_rotas(SP, paradas, 10_000)
        assert len(rotas) == 1
        dist = matriz_distancias([SP, *(p.local for p in paradas)])
        otimo = min(
            distancia_percurso([0, *perm, 0], dist) for perm in itertools.permutations(range(1, 8))
        )
        assert rotas[0].distancia_km <= otimo * 1.10 + 1e-6


def test_dois_opt_desfaz_cruzamento() -> None:
    # Quadrado visitado em "X" (cruzado): 2-opt deve devolver o perímetro.
    pontos = [Ponto(0, 0), Ponto(0, 1), Ponto(1, 1), Ponto(1, 0)]
    dist = matriz_distancias(pontos)
    cruzado = [0, 2, 1, 3, 0]
    melhorado = dois_opt(cruzado, dist)
    assert distancia_percurso(melhorado, dist) < distancia_percurso(cruzado, dist)

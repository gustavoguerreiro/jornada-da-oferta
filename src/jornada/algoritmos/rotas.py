"""Planejamento de rotas de coleta: problema de roteamento de veículos com capacidade (CVRP).

O comprador (depósito) precisa buscar vários lotes aceitos com caminhões de capacidade
limitada. Achar a solução ótima do CVRP é NP-difícil, então usamos duas heurísticas
clássicas, que juntas dão resultados bons em tempo polinomial:

1. **Clarke-Wright (savings), O(n² log n):** começa com uma rota por parada
   (depósito -> i -> depósito). A "economia" de juntar i e j é
   s(i, j) = d(0, i) + d(0, j) - d(i, j). As junções são feitas em ordem decrescente de
   economia, sempre respeitando a capacidade do caminhão.
2. **2-opt, O(n²) por passada:** melhora cada rota invertendo trechos enquanto isso
   reduzir a distância, o que remove os "cruzamentos" da rota.
"""

import uuid
from dataclasses import dataclass
from itertools import pairwise

from jornada.algoritmos.geo import Ponto, haversine_km

EPSILON = 1e-9


class CargaExcedeCapacidade(ValueError):
    def __init__(self, parada_id: uuid.UUID, carga_kg: float, capacidade_kg: float) -> None:
        super().__init__(
            f"Lote {parada_id} ({carga_kg} kg) excede a capacidade do caminhão "
            f"({capacidade_kg} kg)."
        )
        self.parada_id = parada_id


@dataclass(frozen=True, slots=True)
class Parada:
    id: uuid.UUID
    local: Ponto
    carga_kg: float


@dataclass(frozen=True, slots=True)
class Rota:
    paradas: tuple[uuid.UUID, ...]  # ordem de visita (sem o depósito)
    carga_kg: float
    distancia_km: float


def planejar_rotas(deposito: Ponto, paradas: list[Parada], capacidade_kg: float) -> list[Rota]:
    if capacidade_kg <= 0:
        raise ValueError("Capacidade do caminhão deve ser positiva.")
    for p in paradas:
        if p.carga_kg > capacidade_kg + EPSILON:
            raise CargaExcedeCapacidade(p.id, p.carga_kg, capacidade_kg)
    if not paradas:
        return []

    locais = [deposito, *(p.local for p in paradas)]
    dist = matriz_distancias(locais)
    rotas_idx = _clarke_wright(dist, [p.carga_kg for p in paradas], capacidade_kg)

    resultado: list[Rota] = []
    for rota in rotas_idx:
        melhorada = dois_opt([0, *rota, 0], dist)
        visitas = melhorada[1:-1]
        resultado.append(
            Rota(
                paradas=tuple(paradas[i - 1].id for i in visitas),
                carga_kg=sum(paradas[i - 1].carga_kg for i in visitas),
                distancia_km=round(distancia_percurso(melhorada, dist), 3),
            )
        )
    # Ordem determinística: rotas mais longas primeiro (saem mais cedo).
    resultado.sort(key=lambda r: (-r.distancia_km, str(r.paradas[0])))
    return resultado


def matriz_distancias(locais: list[Ponto]) -> list[list[float]]:
    n = len(locais)
    dist = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            dist[i][j] = dist[j][i] = haversine_km(locais[i], locais[j])
    return dist


def distancia_percurso(percurso: list[int], dist: list[list[float]]) -> float:
    return sum(dist[a][b] for a, b in pairwise(percurso))


def _clarke_wright(
    dist: list[list[float]], cargas: list[float], capacidade: float
) -> list[list[int]]:
    """Retorna rotas como listas de índices (1..n) na matriz de distâncias."""
    n = len(cargas)
    rotas: dict[int, list[int]] = {i: [i] for i in range(1, n + 1)}
    rota_de: dict[int, int] = {i: i for i in range(1, n + 1)}
    carga: dict[int, float] = {i: cargas[i - 1] for i in range(1, n + 1)}

    economias = sorted(
        (
            (dist[0][i] + dist[0][j] - dist[i][j], i, j)
            for i in range(1, n + 1)
            for j in range(i + 1, n + 1)
        ),
        reverse=True,
    )

    for economia, i, j in economias:
        if economia <= EPSILON:
            break  # dali em diante nenhuma junção encurta o percurso
        ri, rj = rota_de[i], rota_de[j]
        if ri == rj or carga[ri] + carga[rj] > capacidade + EPSILON:
            continue
        a, b = rotas[ri], rotas[rj]
        # i e j precisam estar nas pontas das suas rotas para serem ligados diretamente.
        if i not in (a[0], a[-1]) or j not in (b[0], b[-1]):
            continue
        if a[-1] != i:
            a.reverse()
        if b[0] != j:
            b.reverse()
        a.extend(b)
        carga[ri] += carga.pop(rj)
        for no in rotas.pop(rj):
            rota_de[no] = ri

    return [rotas[k] for k in sorted(rotas)]


def dois_opt(percurso: list[int], dist: list[list[float]]) -> list[int]:
    """Melhora local 2-opt. `percurso` começa e termina no depósito (índice 0)."""
    melhor = percurso[:]
    melhorou = True
    while melhorou:
        melhorou = False
        for i in range(1, len(melhor) - 2):
            for k in range(i + 1, len(melhor) - 1):
                a, b = melhor[i - 1], melhor[i]
                c, e = melhor[k], melhor[k + 1]
                delta = dist[a][c] + dist[b][e] - dist[a][b] - dist[c][e]
                if delta < -EPSILON:
                    melhor[i : k + 1] = reversed(melhor[i : k + 1])
                    melhorou = True
    return melhor

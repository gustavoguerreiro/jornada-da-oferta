"""Matching oferta -> compradores.

Dado um lote ofertado, encontra os K compradores mais indicados.

Etapas:
1. Filtros eliminatórios (aceita o material? tem capacidade? a oferta está no raio de
   atuação dele?).
2. Pontuação multicritério normalizada em [0, 1]:
   proximidade (peso 0.5), reputação (0.3) e folga de capacidade (0.2).
3. Seleção dos K melhores com heap: O(n log k) em vez de ordenar tudo, O(n log n).
   Com k << n (ex.: 5 de 10 mil compradores) a diferença é relevante.

Empates são desfeitos de forma determinística (menor distância e depois id), o que deixa
o resultado reprodutível e testável.
"""

import heapq
import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from jornada.algoritmos.geo import Ponto, haversine_km

PESO_PROXIMIDADE = 0.5
PESO_REPUTACAO = 0.3
PESO_FOLGA = 0.2
NOTA_MAXIMA = 5.0


@dataclass(frozen=True, slots=True)
class LoteOfertado:
    material: str
    quantidade_kg: float
    local: Ponto | None


@dataclass(frozen=True, slots=True)
class Candidato:
    comprador_id: uuid.UUID
    materiais_aceitos: frozenset[str]
    local: Ponto
    raio_atuacao_km: float
    avaliacao: float
    capacidade_disponivel_kg: float


@dataclass(frozen=True, slots=True)
class Sugestao:
    comprador_id: uuid.UUID
    pontuacao: float
    distancia_km: float | None


def pontuar(lote: LoteOfertado, candidato: Candidato) -> Sugestao | None:
    """Retorna a sugestão pontuada, ou None se o candidato for eliminado."""
    if lote.material not in candidato.materiais_aceitos:
        return None
    if candidato.capacidade_disponivel_kg < lote.quantidade_kg:
        return None

    distancia: float | None = None
    if lote.local is not None:
        distancia = haversine_km(lote.local, candidato.local)
        if distancia > candidato.raio_atuacao_km:
            return None
        proximidade = 1.0 - distancia / candidato.raio_atuacao_km
    else:
        # Sem coordenadas não dá para medir distância: componente neutro.
        proximidade = 0.5

    reputacao = max(0.0, min(candidato.avaliacao, NOTA_MAXIMA)) / NOTA_MAXIMA
    # Folga 1.0 quando o comprador tem pelo menos o dobro da capacidade necessária.
    folga = min(1.0, candidato.capacidade_disponivel_kg / (2 * lote.quantidade_kg))

    pontuacao = PESO_PROXIMIDADE * proximidade + PESO_REPUTACAO * reputacao + PESO_FOLGA * folga
    return Sugestao(candidato.comprador_id, round(pontuacao, 6), distancia)


def melhores_compradores(
    lote: LoteOfertado, candidatos: Iterable[Candidato], k: int
) -> list[Sugestao]:
    """Top-K compradores para o lote, do melhor para o pior. O(n log k)."""
    if k <= 0:
        return []

    pontuados = (s for c in candidatos if (s := pontuar(lote, c)) is not None)

    def chave(s: Sugestao) -> tuple[float, float, str]:
        # nlargest pega os MAIORES: maior pontuação, MENOR distância, menor id.
        distancia = s.distancia_km if s.distancia_km is not None else float("inf")
        return (s.pontuacao, -distancia, _inverter(str(s.comprador_id)))

    return heapq.nlargest(k, pontuados, key=chave)


def _inverter(texto: str) -> str:
    """Faz 'menor string' virar 'maior chave' para o desempate em nlargest."""
    return "".join(chr(0x10FFFF - ord(c)) for c in texto)

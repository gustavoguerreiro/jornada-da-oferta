"""Funções geográficas."""

import math
from dataclasses import dataclass

RAIO_TERRA_KM = 6371.0088


@dataclass(frozen=True, slots=True)
class Ponto:
    latitude: float
    longitude: float


def haversine_km(a: Ponto, b: Ponto) -> float:
    """Distância em linha reta (grande círculo) entre dois pontos, em km. O(1).

    É uma aproximação: em produção a rota real viria de um motor de roteamento
    (OSRM, Google Routes). Para ranquear e comparar candidatos, linha reta é suficiente.
    """
    lat1, lon1 = math.radians(a.latitude), math.radians(a.longitude)
    lat2, lon2 = math.radians(b.latitude), math.radians(b.longitude)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * RAIO_TERRA_KM * math.asin(min(1.0, math.sqrt(h)))


def caixa_delimitadora(centro: Ponto, raio_km: float) -> tuple[float, float, float, float]:
    """Retângulo (lat_min, lat_max, lon_min, lon_max) que contém o círculo de raio `raio_km`.

    Usado como pré-filtro barato no SQL (aproveita índice em latitude/longitude)
    antes do cálculo exato de haversine em memória.
    """
    delta_lat = math.degrees(raio_km / RAIO_TERRA_KM)
    cos_lat = math.cos(math.radians(centro.latitude))
    delta_lon = 180.0 if cos_lat < 1e-9 else math.degrees(raio_km / (RAIO_TERRA_KM * cos_lat))
    return (
        centro.latitude - delta_lat,
        centro.latitude + delta_lat,
        centro.longitude - delta_lon,
        centro.longitude + delta_lon,
    )

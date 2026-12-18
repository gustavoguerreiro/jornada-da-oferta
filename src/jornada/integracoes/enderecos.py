"""Integrações de endereço: ViaCEP (endereço) e Nominatim/BrasilAPI (coordenadas).

As coordenadas passam por uma cadeia de provedores com fallback:
1. Nominatim/OpenStreetMap a partir do endereço textual (precisão de rua);
2. BrasilAPI CEP v2. Na prática ela devolve o centro da cidade para vários CEPs (todos
   os de São Paulo testados vieram com a mesma coordenada), então é só o último recurso.
   Ver docs/adr/0005-geocodificacao.md.
Todas as respostas ficam no Redis: CEP é um dado praticamente imutável, e as APIs
públicas têm limite de uso. O Nominatim exige no máximo 1 requisição por segundo, o que
é garantido por um espaçador distribuído (vale para todos os workers ao mesmo tempo).
"""

import logging
from typing import Any, TypedDict

from jornada.cache import Cache, Espacador
from jornada.integracoes.http import ClienteIntegracao, ErroIntegracaoPermanente

logger = logging.getLogger(__name__)


class Endereco(TypedDict):
    cep: str
    logradouro: str
    bairro: str
    cidade: str
    uf: str


class Coordenadas(TypedDict):
    latitude: float
    longitude: float


def normalizar_cep(cep: str) -> str:
    return "".join(c for c in cep if c.isdigit())


class ServicoEnderecos:
    def __init__(
        self,
        viacep: ClienteIntegracao,
        brasilapi: ClienteIntegracao,
        nominatim: ClienteIntegracao,
        cache: Cache,
        url_viacep: str,
        url_brasilapi: str,
        url_nominatim: str = "https://nominatim.openstreetmap.org",
        ttl: int = 604800,
        ttl_negativo: int = 3600,
        espacador: Espacador | None = None,
        intervalo_espacador_ms: int = 1100,
    ) -> None:
        self._espacador = espacador
        self._intervalo_espacador_ms = intervalo_espacador_ms
        self._viacep = viacep
        self._brasilapi = brasilapi
        self._nominatim = nominatim
        self._cache = cache
        self._url_viacep = url_viacep.rstrip("/")
        self._url_brasilapi = url_brasilapi.rstrip("/")
        self._url_nominatim = url_nominatim.rstrip("/")
        self._ttl = ttl
        self._ttl_negativo = ttl_negativo

    async def buscar_endereco(self, cep: str) -> Endereco | None:
        """Endereço do CEP, ou None se o CEP não existir."""
        cep = normalizar_cep(cep)
        if len(cep) != 8:
            return None

        async def consultar() -> Endereco | None:
            resposta = await self._viacep.requisitar("GET", f"{self._url_viacep}/{cep}/json/")
            dados: dict[str, Any] = resposta.json()
            if dados.get("erro"):
                return None
            return Endereco(
                cep=cep,
                logradouro=dados.get("logradouro", ""),
                bairro=dados.get("bairro", ""),
                cidade=dados["localidade"],
                uf=dados["uf"],
            )

        resultado: Endereco | None = await self._cache.obter_ou_calcular(
            f"cep:{cep}", self._ttl, consultar, ttl_negativo=self._ttl_negativo
        )
        return resultado

    async def buscar_coordenadas(self, endereco: Endereco) -> Coordenadas | None:
        async def consultar() -> Coordenadas | None:
            for provedor in (self._coordenadas_nominatim, self._coordenadas_brasilapi):
                try:
                    coordenadas = await provedor(endereco)
                except ErroIntegracaoPermanente as exc:
                    logger.info("Provedor de coordenadas falhou: %s", exc)
                    continue
                if coordenadas is not None:
                    return coordenadas
            return None

        resultado: Coordenadas | None = await self._cache.obter_ou_calcular(
            f"coord:{endereco['cep']}", self._ttl, consultar, ttl_negativo=self._ttl_negativo
        )
        return resultado

    async def _coordenadas_brasilapi(self, endereco: Endereco) -> Coordenadas | None:
        resposta = await self._brasilapi.requisitar(
            "GET", f"{self._url_brasilapi}/cep/v2/{endereco['cep']}"
        )
        coord = (resposta.json().get("location") or {}).get("coordinates") or {}
        return _para_coordenadas(coord.get("latitude"), coord.get("longitude"))

    async def _coordenadas_nominatim(self, endereco: Endereco) -> Coordenadas | None:
        params = {
            "street": endereco["logradouro"],
            "city": endereco["cidade"],
            "state": endereco["uf"],
            "country": "Brasil",
            "format": "jsonv2",
            "limit": "1",
        }
        if self._espacador is not None:
            await self._espacador.aguardar("nominatim", self._intervalo_espacador_ms)
        resposta = await self._nominatim.requisitar(
            "GET", f"{self._url_nominatim}/search", params=params
        )
        resultados = resposta.json()
        if not resultados:
            return None
        return _para_coordenadas(resultados[0].get("lat"), resultados[0].get("lon"))


def _para_coordenadas(lat: Any, lon: Any) -> Coordenadas | None:
    try:
        return Coordenadas(latitude=float(lat), longitude=float(lon))
    except (TypeError, ValueError):
        return None

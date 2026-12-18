"""Integrações com parceiros: cotação de materiais e emissão de MTR.

Em produção seriam APIs de terceiros (bolsa de recicláveis, SINIR/órgão ambiental). Aqui
apontam para o `simulador`, um serviço do docker-compose que imita os parceiros: latência
variável e falhas aleatórias, para exercitar retry, idempotência e circuit breaker.
"""

from decimal import Decimal
from typing import Any

from jornada.cache import Cache
from jornada.integracoes.http import ClienteIntegracao


class ServicoCotacao:
    def __init__(self, cliente: ClienteIntegracao, cache: Cache, url: str, ttl: int) -> None:
        self._cliente = cliente
        self._cache = cache
        self._url = url.rstrip("/")
        self._ttl = ttl

    async def preco_referencia_kg(self, material: str) -> Decimal:
        async def consultar() -> str:
            resposta = await self._cliente.requisitar("GET", f"{self._url}/cotacoes/{material}")
            return str(resposta.json()["preco_kg"])

        # Cotação muda ao longo do dia, mas não a cada segundo: TTL curto.
        valor: str = await self._cache.obter_ou_calcular(
            f"cotacao:{material}", self._ttl, consultar
        )
        return Decimal(valor)


class ServicoMtr:
    """Emissão do Manifesto de Transporte de Resíduos."""

    def __init__(self, cliente: ClienteIntegracao, url: str) -> None:
        self._cliente = cliente
        self._url = url.rstrip("/")

    async def emitir(self, coleta_id: str, dados: dict[str, Any]) -> str:
        # A Idempotency-Key é o id da coleta: se o worker cair depois de o parceiro emitir e
        # antes de gravarmos o número, o retry recebe o MESMO MTR em vez de duplicar.
        resposta = await self._cliente.requisitar(
            "POST",
            f"{self._url}/mtr",
            json=dados,
            headers={"Idempotency-Key": f"coleta-{coleta_id}"},
        )
        numero: str = resposta.json()["numero"]
        return numero

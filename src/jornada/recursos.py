"""Composição de dependências (composition root).

API, worker e serviço de notificações montam os mesmos recursos por aqui. Nos testes,
cada peça pode ser substituída.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from jornada.cache import Cache, Espacador, Idempotencia, LimitadorTaxa
from jornada.config import Configuracoes
from jornada.db import criar_engine, criar_fabrica_sessoes
from jornada.integracoes.enderecos import ServicoEnderecos
from jornada.integracoes.http import ClienteIntegracao, criar_cliente_http
from jornada.integracoes.parceiros import ServicoCotacao, ServicoMtr


@dataclass
class Recursos:
    config: Configuracoes
    engine: AsyncEngine
    sessoes: async_sessionmaker[AsyncSession]
    redis: Redis
    http: httpx.AsyncClient
    cache: Cache
    idempotencia: Idempotencia
    limitador: LimitadorTaxa
    enderecos: ServicoEnderecos
    cotacao: ServicoCotacao
    mtr: ServicoMtr


def montar_recursos(
    config: Configuracoes, engine: AsyncEngine, redis: Redis, http: httpx.AsyncClient
) -> Recursos:
    cache = Cache(redis)
    return Recursos(
        config=config,
        engine=engine,
        sessoes=criar_fabrica_sessoes(engine),
        redis=redis,
        http=http,
        cache=cache,
        idempotencia=Idempotencia(redis, config.ttl_idempotencia),
        limitador=LimitadorTaxa(redis),
        enderecos=ServicoEnderecos(
            viacep=ClienteIntegracao(http, "viacep"),
            brasilapi=ClienteIntegracao(http, "brasilapi"),
            nominatim=ClienteIntegracao(http, "nominatim", tentativas=2),
            cache=cache,
            url_viacep=config.viacep_url,
            url_brasilapi=config.brasilapi_url,
            ttl=config.ttl_cache_cep,
            ttl_negativo=config.ttl_cache_cep_invalido,
            espacador=Espacador(redis),
            intervalo_espacador_ms=config.intervalo_nominatim_ms,
        ),
        cotacao=ServicoCotacao(
            ClienteIntegracao(http, "cotacao"),
            cache,
            config.simulador_url,
            config.ttl_cache_cotacao,
        ),
        mtr=ServicoMtr(ClienteIntegracao(http, "mtr", tentativas=4), config.simulador_url),
    )


@asynccontextmanager
async def abrir_recursos(
    config: Configuracoes, *, sem_pool: bool = False
) -> AsyncIterator[Recursos]:
    engine = criar_engine(config.database_url, sem_pool=sem_pool)
    redis = Redis.from_url(config.redis_url)
    http = criar_cliente_http(config.http_timeout_segundos)
    try:
        yield montar_recursos(config, engine, redis, http)
    finally:
        await http.aclose()
        await redis.aclose()
        await engine.dispose()

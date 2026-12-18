"""Fixtures compartilhadas.

Os testes de integração usam Postgres e Redis REAIS:
- no CI, apontando para serviços via JORNADA_TESTE_DATABASE_URL / JORNADA_TESTE_REDIS_URL;
- localmente, sobem containers descartáveis com testcontainers.
O esquema é criado rodando as migrações do Alembic, então as migrações também são testadas.
"""

import os
import uuid
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx
from alembic import command
from alembic.config import Config
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from jornada.api.app import criar_app
from jornada.config import Configuracoes
from jornada.db import criar_engine
from jornada.integracoes.http import _DISJUNTORES
from jornada.modelos import Base
from jornada.recursos import Recursos, montar_recursos

SIMULADOR = "http://simulador.teste"
VIACEP = "https://viacep.teste/ws"
BRASILAPI = "https://brasilapi.teste/api"


@pytest.fixture(scope="session")
def url_postgres() -> Iterator[str]:
    if url := os.getenv("JORNADA_TESTE_DATABASE_URL"):
        yield url
        return
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine", driver="asyncpg") as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="session")
def url_redis() -> Iterator[str]:
    if url := os.getenv("JORNADA_TESTE_REDIS_URL"):
        yield url
        return
    from testcontainers.community.redis import RedisContainer

    with RedisContainer("redis:7-alpine") as r:
        yield f"redis://{r.get_container_host_ip()}:{r.get_exposed_port(6379)}/0"


@pytest.fixture(scope="session")
def config(url_postgres: str, url_redis: str) -> Configuracoes:
    return Configuracoes(
        database_url=url_postgres,
        redis_url=url_redis,
        rabbitmq_url="memory://",
        viacep_url=VIACEP,
        brasilapi_url=BRASILAPI,
        simulador_url=SIMULADOR,
        limite_propostas_por_minuto=5,
        intervalo_nominatim_ms=5,
    )


@pytest.fixture(scope="session")
def _migracoes(config: Configuracoes) -> None:
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.attributes["database_url"] = config.database_url
    command.upgrade(alembic_cfg, "head")


@pytest.fixture(scope="session")
async def engine(config: Configuracoes, _migracoes: None) -> AsyncIterator[AsyncEngine]:
    eng = criar_engine(config.database_url)
    yield eng
    await eng.dispose()


@pytest.fixture
async def redis(config: Configuracoes) -> AsyncIterator[Redis]:
    cliente = Redis.from_url(config.redis_url)
    await cliente.flushdb()
    yield cliente
    await cliente.aclose()


@pytest.fixture(autouse=True)
def _disjuntores_limpos() -> None:
    _DISJUNTORES.clear()


@pytest.fixture
async def banco_limpo(engine: AsyncEngine) -> AsyncIterator[None]:
    yield
    tabelas = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    async with engine.begin() as conexao:
        await conexao.execute(text(f"TRUNCATE {tabelas} RESTART IDENTITY CASCADE"))


@pytest.fixture
def api_externa() -> Iterator[respx.MockRouter]:
    """Todas as chamadas HTTP externas são interceptadas: teste nunca depende de internet."""
    with respx.mock(assert_all_called=False) as roteador:
        yield roteador


@pytest.fixture
async def recursos(
    config: Configuracoes,
    engine: AsyncEngine,
    redis: Redis,
    banco_limpo: None,
    api_externa: respx.MockRouter,
) -> AsyncIterator[Recursos]:
    async with httpx.AsyncClient() as http:
        rec = montar_recursos(config, engine, redis, http)
        # Retry rápido nos testes
        for cliente in (rec.cotacao._cliente, rec.mtr._cliente):
            cliente._espera_inicial = 0.001
        yield rec


@pytest.fixture
async def cliente(config: Configuracoes, recursos: Recursos) -> AsyncIterator[httpx.AsyncClient]:
    app = criar_app(config, recursos)
    transporte = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transporte, base_url="http://api") as c:
        yield c


# ---------------------------------------------------------------- dados de apoio
def cnpj_aleatorio() -> str:
    return str(uuid.uuid4().int)[:14]


@pytest.fixture
def novo_gerador(cliente: httpx.AsyncClient) -> Any:
    async def _criar(**extra: Any) -> dict[str, Any]:
        corpo = {
            "nome": "Supermercado Bom Preço",
            "cnpj": cnpj_aleatorio(),
            "email": "meio.ambiente@bompreco.teste",
            **extra,
        }
        resposta = await cliente.post("/geradores", json=corpo)
        assert resposta.status_code == 201, resposta.text
        dados: dict[str, Any] = resposta.json()
        return dados

    return _criar


@pytest.fixture
def novo_comprador(cliente: httpx.AsyncClient) -> Any:
    async def _criar(**extra: Any) -> dict[str, Any]:
        corpo = {
            "nome": "Recicla SP",
            "cnpj": cnpj_aleatorio(),
            "email": "compras@reciclasp.teste",
            "materiais_aceitos": ["PAPELAO", "PLASTICO_PET"],
            "capacidade_mensal_kg": "50000",
            "latitude": -23.55,
            "longitude": -46.63,
            "raio_atuacao_km": 80,
            "avaliacao": 4.5,
            **extra,
        }
        resposta = await cliente.post("/compradores", json=corpo)
        assert resposta.status_code == 201, resposta.text
        dados: dict[str, Any] = resposta.json()
        return dados

    return _criar


NOMINATIM = "https://nominatim.openstreetmap.org/search"


def mockar_cep(
    roteador: respx.MockRouter,
    cep: str = "01310100",
    lat: str | None = "-23.5613",
    lon: str | None = "-46.6565",
    logradouro: str = "Avenida Paulista",
) -> None:
    """ViaCEP devolve o endereço; Nominatim devolve as coordenadas (ou nada, se lat=None)."""
    roteador.get(NOMINATIM, params__contains={"street": logradouro}).respond(
        json=[{"lat": lat, "lon": lon}] if lat else []
    )
    roteador.get(f"{VIACEP}/{cep}/json/").respond(
        json={
            "cep": cep,
            "logradouro": logradouro,
            "bairro": "Bela Vista",
            "localidade": "São Paulo",
            "uf": "SP",
        }
    )
    # BrasilAPI (fallback) sem coordenadas: os testes de fallback configuram à parte.
    roteador.get(f"{BRASILAPI}/cep/v2/{cep}").respond(
        json={"cep": cep, "location": {"type": "Point", "coordinates": {}}}
    )


def mockar_cotacao(roteador: respx.MockRouter, preco: str = "0.70") -> None:
    roteador.get(url__regex=rf"{SIMULADOR}/cotacoes/\w+").respond(json={"preco_kg": preco})


PRECO = Decimal("0.80")

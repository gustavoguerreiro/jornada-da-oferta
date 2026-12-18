import pytest
from redis.asyncio import Redis

from jornada.cache import Cache, Idempotencia, LimitadorTaxa
from jornada.dominio import Conflito, LimiteExcedido

pytestmark = pytest.mark.integracao


async def test_cache_aside_calcula_uma_vez(redis: Redis) -> None:
    cache = Cache(redis)
    chamadas = 0

    async def calcular() -> dict[str, int]:
        nonlocal chamadas
        chamadas += 1
        return {"valor": 42}

    assert await cache.obter_ou_calcular("k", 60, calcular) == {"valor": 42}
    assert await cache.obter_ou_calcular("k", 60, calcular) == {"valor": 42}
    assert chamadas == 1
    assert 0 < await redis.ttl("cache:k") <= 60

    await cache.invalidar("k")
    await cache.obter_ou_calcular("k", 60, calcular)
    assert chamadas == 2


async def test_cache_negativo(redis: Redis) -> None:
    cache = Cache(redis)
    chamadas = 0

    async def calcular() -> None:
        nonlocal chamadas
        chamadas += 1

    assert await cache.obter_ou_calcular("x", 60, calcular, ttl_negativo=30) is None
    assert await cache.obter_ou_calcular("x", 60, calcular, ttl_negativo=30) is None
    assert chamadas == 1
    # sem ttl_negativo nada é gravado
    assert await cache.obter_ou_calcular("y", 60, calcular) is None
    assert await redis.exists("cache:y") == 0


async def test_idempotencia_fluxo_completo(redis: Redis) -> None:
    idem = Idempotencia(redis, ttl=60)
    h = idem.hash_corpo({"a": 1})
    assert await idem.iniciar("op", "chave", h) is None

    with pytest.raises(Conflito, match="em processamento"):
        await idem.iniciar("op", "chave", h)

    await idem.concluir("op", "chave", h, {"status": 200, "corpo": {"ok": True}})
    assert await idem.iniciar("op", "chave", h) == {"status": 200, "corpo": {"ok": True}}

    with pytest.raises(Conflito, match="corpo de requisição diferente"):
        await idem.iniciar("op", "chave", idem.hash_corpo({"a": 2}))

    await idem.liberar("op", "chave")
    assert await idem.iniciar("op", "chave", h) is None


async def test_rate_limit_janela_deslizante(redis: Redis) -> None:
    limitador = LimitadorTaxa(redis)
    for _ in range(3):
        await limitador.verificar("cliente-1", limite=3, janela_segundos=60)
    with pytest.raises(LimiteExcedido):
        await limitador.verificar("cliente-1", limite=3, janela_segundos=60)
    # outro identificador tem a própria janela
    await limitador.verificar("cliente-2", limite=3, janela_segundos=60)

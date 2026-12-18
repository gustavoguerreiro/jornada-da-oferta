import asyncio
import time

import pytest
import respx
from redis.asyncio import Redis

from jornada.cache import Espacador
from jornada.integracoes.enderecos import Endereco, normalizar_cep
from jornada.integracoes.http import ErroIntegracao
from jornada.recursos import Recursos
from tests.conftest import BRASILAPI, NOMINATIM, VIACEP, mockar_cep

pytestmark = pytest.mark.integracao

ENDERECO = Endereco(
    cep="01310100", logradouro="Avenida Paulista", bairro="Bela Vista", cidade="São Paulo", uf="SP"
)


def test_normalizar_cep() -> None:
    assert normalizar_cep("01310-100") == "01310100"


async def test_busca_endereco_com_cache(recursos: Recursos, api_externa: respx.MockRouter) -> None:
    mockar_cep(api_externa)
    assert await recursos.enderecos.buscar_endereco("01310-100") == ENDERECO
    assert await recursos.enderecos.buscar_endereco("01310100") == ENDERECO
    chamadas_viacep = [c for c in api_externa.calls if VIACEP in str(c.request.url)]
    assert len(chamadas_viacep) == 1  # a segunda veio do Redis


async def test_cep_inexistente_tem_cache_negativo(
    recursos: Recursos, api_externa: respx.MockRouter
) -> None:
    rota = api_externa.get(f"{VIACEP}/99999999/json/").respond(json={"erro": True})
    assert await recursos.enderecos.buscar_endereco("99999999") is None
    assert await recursos.enderecos.buscar_endereco("99999999") is None
    assert rota.call_count == 1


async def test_cep_mal_formado_nem_consulta(recursos: Recursos) -> None:
    assert await recursos.enderecos.buscar_endereco("123") is None


async def test_viacep_fora_do_ar_sobe_erro_transitorio(
    recursos: Recursos, api_externa: respx.MockRouter
) -> None:
    recursos.enderecos._viacep._espera_inicial = 0.001
    api_externa.get(f"{VIACEP}/01310100/json/").respond(503)
    with pytest.raises(ErroIntegracao):
        await recursos.enderecos.buscar_endereco("01310100")


async def test_coordenadas_pelo_nominatim(
    recursos: Recursos, api_externa: respx.MockRouter
) -> None:
    mockar_cep(api_externa)
    coord = await recursos.enderecos.buscar_coordenadas(ENDERECO)
    assert coord == {"latitude": -23.5613, "longitude": -46.6565}
    params = api_externa.calls.last.request.url.params
    assert (params["street"], params["city"], params["state"]) == (
        "Avenida Paulista",
        "São Paulo",
        "SP",
    )
    # cacheado: segunda consulta não sai para a rede
    total = len(api_externa.calls)
    await recursos.enderecos.buscar_coordenadas(ENDERECO)
    assert len(api_externa.calls) == total


async def test_coordenadas_fallback_brasilapi(
    recursos: Recursos, api_externa: respx.MockRouter
) -> None:
    api_externa.get(NOMINATIM).respond(json=[])
    api_externa.get(f"{BRASILAPI}/cep/v2/01310100").respond(
        json={"location": {"coordinates": {"latitude": "-23.5475", "longitude": "-46.63611"}}}
    )
    coord = await recursos.enderecos.buscar_coordenadas(ENDERECO)
    assert coord == {"latitude": -23.5475, "longitude": -46.63611}


async def test_provedor_com_erro_permanente_passa_para_o_proximo(
    recursos: Recursos, api_externa: respx.MockRouter
) -> None:
    api_externa.get(NOMINATIM).respond(403)
    api_externa.get(f"{BRASILAPI}/cep/v2/01310100").respond(404)
    assert await recursos.enderecos.buscar_coordenadas(ENDERECO) is None


async def test_espacador_distribuido_respeita_intervalo(redis: Redis) -> None:
    espacador = Espacador(redis, espera_s=0.01)
    inicio = time.monotonic()
    await asyncio.gather(*(espacador.aguardar("api", intervalo_ms=100) for _ in range(3)))
    # 3 chamadas com 100 ms de intervalo: a última sai depois de ~200 ms
    assert time.monotonic() - inicio >= 0.19

    await redis.set("espacador:travado", "1", px=10_000)
    with pytest.raises(TimeoutError):
        await espacador.aguardar("travado", intervalo_ms=100, timeout_s=0.05)

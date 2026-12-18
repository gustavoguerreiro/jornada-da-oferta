import pytest
import respx

from jornada.integracoes.enderecos import Endereco, normalizar_cep
from jornada.integracoes.http import ErroIntegracao
from jornada.recursos import Recursos
from tests.conftest import BRASILAPI, VIACEP, mockar_cep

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
    assert api_externa.routes[0].call_count == 1  # segunda veio do Redis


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


async def test_coordenadas_pela_brasilapi(
    recursos: Recursos, api_externa: respx.MockRouter
) -> None:
    mockar_cep(api_externa)
    coord = await recursos.enderecos.buscar_coordenadas(ENDERECO)
    assert coord == {"latitude": -23.5613, "longitude": -46.6565}


async def test_coordenadas_fallback_nominatim(
    recursos: Recursos, api_externa: respx.MockRouter
) -> None:
    api_externa.get(f"{BRASILAPI}/cep/v2/01310100").respond(404)
    nominatim = api_externa.get("https://nominatim.openstreetmap.org/search").respond(
        json=[{"lat": "-23.56", "lon": "-46.65"}]
    )
    coord = await recursos.enderecos.buscar_coordenadas(ENDERECO)
    assert coord == {"latitude": -23.56, "longitude": -46.65}
    assert nominatim.calls.last.request.url.params["city"] == "São Paulo"


async def test_coordenadas_nenhum_provedor_encontra(
    recursos: Recursos, api_externa: respx.MockRouter
) -> None:
    mockar_cep(api_externa, lat=None)
    api_externa.get("https://nominatim.openstreetmap.org/search").respond(json=[])
    assert await recursos.enderecos.buscar_coordenadas(ENDERECO) is None

import httpx
import pytest
import respx

from jornada.integracoes.http import (
    CircuitoAberto,
    ClienteIntegracao,
    DisjuntorCircuito,
    ErroIntegracao,
    ErroIntegracaoPermanente,
    obter_disjuntor,
)

URL = "https://parceiro.teste/recurso"


@pytest.fixture
async def http() -> httpx.AsyncClient:
    return httpx.AsyncClient()


def cliente(http: httpx.AsyncClient, **kw: object) -> ClienteIntegracao:
    return ClienteIntegracao(http, "teste", espera_inicial_s=0.001, **kw)  # type: ignore[arg-type]


@respx.mock
async def test_retry_ate_sucesso(http: httpx.AsyncClient) -> None:
    rota = respx.get(URL).mock(
        side_effect=[httpx.Response(503), httpx.ConnectError("caiu"), httpx.Response(200, json={})]
    )
    resposta = await cliente(http).requisitar("GET", URL)
    assert resposta.status_code == 200
    assert rota.call_count == 3


@respx.mock
async def test_esgota_retries_e_sobe_erro_transitorio(http: httpx.AsyncClient) -> None:
    rota = respx.get(URL).respond(429)
    with pytest.raises(ErroIntegracao):
        await cliente(http, tentativas=2).requisitar("GET", URL)
    assert rota.call_count == 2


@respx.mock
async def test_erro_4xx_nao_tem_retry(http: httpx.AsyncClient) -> None:
    rota = respx.get(URL).respond(400, text="inválido")
    with pytest.raises(ErroIntegracaoPermanente, match="HTTP 400"):
        await cliente(http).requisitar("GET", URL)
    assert rota.call_count == 1


@respx.mock
async def test_circuit_breaker_abre_e_falha_rapido(http: httpx.AsyncClient) -> None:
    rota = respx.get(URL).respond(500)
    disjuntor = DisjuntorCircuito("teste", limite_falhas=2, tempo_aberto_s=60)
    c = cliente(http, tentativas=1, disjuntor=disjuntor)
    for _ in range(2):
        with pytest.raises(ErroIntegracao):
            await c.requisitar("GET", URL)
    with pytest.raises(CircuitoAberto):
        await c.requisitar("GET", URL)
    assert rota.call_count == 2  # a terceira nem saiu


@respx.mock
async def test_circuit_breaker_meio_aberto_fecha_no_sucesso(http: httpx.AsyncClient) -> None:
    respx.get(URL).mock(side_effect=[httpx.Response(500), httpx.Response(200)])
    disjuntor = DisjuntorCircuito("teste", limite_falhas=1, tempo_aberto_s=0)
    c = cliente(http, tentativas=1, disjuntor=disjuntor)
    with pytest.raises(ErroIntegracao):
        await c.requisitar("GET", URL)
    # tempo_aberto 0: já está "meio-aberto" e deixa passar uma chamada
    assert (await c.requisitar("GET", URL)).status_code == 200
    disjuntor.verificar()


def test_disjuntor_compartilhado_por_nome() -> None:
    assert obter_disjuntor("x") is obter_disjuntor("x")
    assert obter_disjuntor("x") is not obter_disjuntor("y")

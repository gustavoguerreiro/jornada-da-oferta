import uuid
from typing import Any

import httpx
import pytest
import respx

from jornada.recursos import Recursos
from jornada.servicos import ofertas as servico_ofertas
from tests.conftest import SIMULADOR, VIACEP, mockar_cep, mockar_cotacao
from tests.integracao.apoio import criar_oferta_aberta

pytestmark = pytest.mark.integracao


def corpo_oferta(gerador_id: str, **extra: Any) -> dict[str, Any]:
    return {
        "gerador_id": gerador_id,
        "material": "PLASTICO_PET",
        "quantidade_kg": "500",
        "preco_minimo_kg": "2.00",
        "cep": "01310100",
        **extra,
    }


async def test_saude(cliente: httpx.AsyncClient) -> None:
    assert (await cliente.get("/saude/vivo")).json() == {"status": "ok"}
    pronto = await cliente.get("/saude/pronto")
    assert pronto.status_code == 200
    assert pronto.json()["dependencias"] == {"postgres": "ok", "redis": "ok"}
    assert "X-Request-ID" in pronto.headers


async def test_cadastros_e_validacoes(cliente: httpx.AsyncClient, novo_comprador: Any) -> None:
    comprador = await novo_comprador(cnpj="11.222.333/0001-81")
    assert comprador["cnpj"] == "11222333000181"
    assert (await cliente.get(f"/compradores/{comprador['id']}")).json()["nome"] == "Recicla SP"
    assert (await cliente.get(f"/compradores/{uuid.uuid4()}")).status_code == 404

    duplicado = await cliente.post(
        "/compradores",
        json={**comprador, "cnpj": "11222333000181", "capacidade_mensal_kg": "10"},
    )
    assert duplicado.status_code == 409

    gerador = {"nome": "Fábrica", "cnpj": "11222333000999", "email": "a@b.co"}
    assert (await cliente.post("/geradores", json=gerador)).status_code == 201
    assert (await cliente.post("/geradores", json=gerador)).status_code == 409

    invalido = await cliente.post("/geradores", json={**gerador, "cnpj": "123"})
    assert invalido.status_code == 422


async def test_criar_oferta_valida_entrada(cliente: httpx.AsyncClient, novo_gerador: Any) -> None:
    gerador = await novo_gerador()
    assert (
        await cliente.post("/ofertas", json=corpo_oferta(gerador["id"], cep="1"))
    ).status_code == 422
    assert (
        await cliente.post("/ofertas", json=corpo_oferta(gerador["id"], quantidade_kg="0"))
    ).status_code == 422
    assert (
        await cliente.post("/ofertas", json=corpo_oferta(gerador["id"], material="OURO"))
    ).status_code == 422
    inexistente = await cliente.post("/ofertas", json=corpo_oferta(str(uuid.uuid4())))
    assert inexistente.status_code == 404
    assert inexistente.json() == {"codigo": "nao_encontrado", "mensagem": "Gerador não encontrado."}


async def test_criar_oferta_idempotente(cliente: httpx.AsyncClient, novo_gerador: Any) -> None:
    gerador = await novo_gerador()
    cabecalho = {"Idempotency-Key": "pedido-123"}
    r1 = await cliente.post("/ofertas", json=corpo_oferta(gerador["id"]), headers=cabecalho)
    r2 = await cliente.post("/ofertas", json=corpo_oferta(gerador["id"]), headers=cabecalho)
    assert r1.status_code == r2.status_code == 202
    assert r1.json()["id"] == r2.json()["id"]
    assert r2.headers["Idempotent-Replayed"] == "true"
    assert (await cliente.get("/ofertas")).json()["total"] == 1

    outro_corpo = await cliente.post(
        "/ofertas", json=corpo_oferta(gerador["id"], quantidade_kg="1"), headers=cabecalho
    )
    assert outro_corpo.status_code == 409


async def test_idempotencia_libera_chave_quando_falha(
    cliente: httpx.AsyncClient, novo_gerador: Any
) -> None:
    corpo = corpo_oferta(str(uuid.uuid4()))
    cabecalho = {"Idempotency-Key": "k"}
    assert (await cliente.post("/ofertas", json=corpo, headers=cabecalho)).status_code == 404
    assert (await cliente.post("/ofertas", json=corpo, headers=cabecalho)).status_code == 404


async def test_listagem_com_filtros_e_paginacao(
    cliente: httpx.AsyncClient, novo_gerador: Any
) -> None:
    g1, g2 = await novo_gerador(), await novo_gerador()
    for _ in range(3):
        await cliente.post("/ofertas", json=corpo_oferta(g1["id"]))
    await cliente.post("/ofertas", json=corpo_oferta(g2["id"], material="VIDRO"))

    pagina = (await cliente.get("/ofertas", params={"limite": 2})).json()
    assert pagina["total"] == 4 and len(pagina["itens"]) == 2
    segunda = (await cliente.get("/ofertas", params={"limite": 2, "deslocamento": 2})).json()
    assert {o["id"] for o in pagina["itens"]}.isdisjoint(o["id"] for o in segunda["itens"])

    assert (await cliente.get("/ofertas", params={"gerador_id": g1["id"]})).json()["total"] == 3
    assert (await cliente.get("/ofertas", params={"material": "VIDRO"})).json()["total"] == 1
    filtro = {"status": "PENDENTE_ENRIQUECIMENTO"}
    assert (await cliente.get("/ofertas", params=filtro)).json()["total"] == 4
    assert (await cliente.get("/ofertas", params={"limite": 500})).status_code == 422


async def test_cep_inexistente_rejeita_oferta(
    cliente: httpx.AsyncClient,
    recursos: Recursos,
    api_externa: respx.MockRouter,
    novo_gerador: Any,
) -> None:
    api_externa.get(f"{VIACEP}/00000000/json/").respond(json={"erro": "true"})
    gerador = await novo_gerador()
    oferta = (
        await cliente.post("/ofertas", json=corpo_oferta(gerador["id"], cep="00000-000"))
    ).json()
    status = await servico_ofertas.enriquecer_oferta(
        recursos.sessoes, uuid.UUID(oferta["id"]), recursos.enderecos, recursos.cotacao
    )
    assert status == "REJEITADA"
    atual = (await cliente.get(f"/ofertas/{oferta['id']}")).json()
    assert atual["motivo_rejeicao"] == "CEP 00000000 não encontrado."
    # reprocessar é inofensivo
    assert (
        await servico_ofertas.enriquecer_oferta(
            recursos.sessoes, uuid.UUID(oferta["id"]), recursos.enderecos, recursos.cotacao
        )
        is None
    )


async def test_cotacao_fora_do_ar_nao_bloqueia_a_oferta(
    cliente: httpx.AsyncClient,
    recursos: Recursos,
    api_externa: respx.MockRouter,
    novo_gerador: Any,
) -> None:
    mockar_cep(api_externa)
    api_externa.get(url__regex=rf"{SIMULADOR}/cotacoes/.*").respond(503)
    gerador = await novo_gerador()
    oferta = await criar_oferta_aberta(
        cliente, recursos, gerador["id"], latitude=-23.0, longitude=-46.0
    )
    assert oferta["status"] == "ABERTA"
    assert oferta["preco_referencia_kg"] is None
    # coordenadas informadas pelo cliente são preservadas (sem geocodificação)
    assert (oferta["latitude"], oferta["longitude"]) == (-23.0, -46.0)


async def test_cancelar_oferta(
    cliente: httpx.AsyncClient,
    recursos: Recursos,
    api_externa: respx.MockRouter,
    novo_gerador: Any,
    novo_comprador: Any,
) -> None:
    mockar_cep(api_externa)
    mockar_cotacao(api_externa)
    gerador = await novo_gerador()
    comprador = await novo_comprador()
    oferta = await criar_oferta_aberta(cliente, recursos, gerador["id"])
    url = f"/ofertas/{oferta['id']}"
    await cliente.post(f"{url}/propostas", json={"comprador_id": comprador["id"], "preco_kg": "1"})

    cancelada = await cliente.post(f"{url}/cancelar")
    assert cancelada.json()["status"] == "CANCELADA"
    assert [p["status"] for p in (await cliente.get(f"{url}/propostas")).json()] == ["RECUSADA"]

    de_novo = await cliente.post(f"{url}/cancelar")
    assert de_novo.status_code == 409
    assert de_novo.json()["codigo"] == "transicao_invalida"
    assert (await cliente.post(f"/ofertas/{uuid.uuid4()}/cancelar")).status_code == 404

    # oferta cancelada não é enriquecida nem recebe matching
    async with recursos.sessoes() as sessao:
        assert await servico_ofertas.calcular_matching(sessao, uuid.UUID(oferta["id"]), 5) == []


async def test_rate_limit_de_propostas(
    cliente: httpx.AsyncClient,
    recursos: Recursos,
    api_externa: respx.MockRouter,
    novo_gerador: Any,
    novo_comprador: Any,
) -> None:
    mockar_cep(api_externa)
    mockar_cotacao(api_externa)
    gerador = await novo_gerador()
    comprador = await novo_comprador()
    ofertas = [await criar_oferta_aberta(cliente, recursos, gerador["id"]) for _ in range(6)]
    codigos = [
        (
            await cliente.post(
                f"/ofertas/{o['id']}/propostas",
                json={"comprador_id": comprador["id"], "preco_kg": "1"},
            )
        ).status_code
        for o in ofertas
    ]
    assert codigos == [201] * 5 + [429]  # limite configurado nos testes: 5/min


async def test_nao_encontrados(cliente: httpx.AsyncClient) -> None:
    aleatorio = uuid.uuid4()
    assert (await cliente.get(f"/ofertas/{aleatorio}")).status_code == 404
    assert (await cliente.get(f"/ofertas/{aleatorio}/sugestoes")).status_code == 404
    assert (await cliente.get(f"/coletas/{aleatorio}")).status_code == 404
    assert (await cliente.post(f"/coletas/{aleatorio}/concluir")).status_code == 404
    proposta = await cliente.post(
        f"/ofertas/{aleatorio}/propostas", json={"comprador_id": str(aleatorio), "preco_kg": "1"}
    )
    assert proposta.status_code == 404
    plano = await cliente.post(
        "/coletas/planejar",
        json={
            "comprador_id": str(aleatorio),
            "capacidade_caminhao_kg": "10",
            "data_prevista": "2026-12-21",
        },
    )
    assert plano.status_code == 404

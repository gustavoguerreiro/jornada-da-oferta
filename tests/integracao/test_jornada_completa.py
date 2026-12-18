"""A jornada da oferta de ponta a ponta: do cadastro à coleta concluída com MTR."""

import uuid
from typing import Any

import httpx
import pytest
import respx

from jornada.recursos import Recursos
from jornada.servicos import coletas as servico_coletas
from tests.conftest import SIMULADOR, mockar_cep, mockar_cotacao
from tests.integracao.apoio import (
    criar_oferta_aberta,
    entregar_notificacoes,
    publicar_tudo,
)

pytestmark = pytest.mark.integracao


async def test_jornada_completa(
    cliente: httpx.AsyncClient,
    recursos: Recursos,
    api_externa: respx.MockRouter,
    novo_gerador: Any,
    novo_comprador: Any,
) -> None:
    mockar_cep(api_externa)
    mockar_cep(
        api_externa,
        cep="04538133",
        lat="-23.5868",
        lon="-46.6822",
        logradouro="Avenida Brigadeiro Faria Lima",
    )
    mockar_cotacao(api_externa, "0.70")

    gerador = await novo_gerador()
    perto = await novo_comprador(nome="Perto", latitude=-23.56, longitude=-46.65, avaliacao=4.0)
    melhor = await novo_comprador(nome="Melhor", latitude=-23.57, longitude=-46.66, avaliacao=5.0)
    so_vidro = await novo_comprador(nome="Vidro", materiais_aceitos=["VIDRO"])
    no_rio = await novo_comprador(nome="Rio", latitude=-22.90, longitude=-43.17)

    # 1) oferta publicada, enriquecida e com matching calculado
    oferta = await criar_oferta_aberta(cliente, recursos, gerador["id"])
    assert oferta["status"] == "ABERTA"
    assert oferta["cidade"] == "São Paulo"
    assert oferta["latitude"] == pytest.approx(-23.5613)
    assert oferta["preco_referencia_kg"] == "0.7000"

    sugestoes = (await cliente.get(f"/ofertas/{oferta['id']}/sugestoes")).json()
    sugeridos = [s["comprador_id"] for s in sugestoes]
    assert set(sugeridos) == {perto["id"], melhor["id"]}  # vidro e Rio filtrados
    assert so_vidro["id"] not in sugeridos and no_rio["id"] not in sugeridos

    # 2) propostas
    url_propostas = f"/ofertas/{oferta['id']}/propostas"
    abaixo = await cliente.post(
        url_propostas, json={"comprador_id": perto["id"], "preco_kg": "0.50"}
    )
    assert abaixo.status_code == 422
    assert abaixo.json()["codigo"] == "erro_dominio"

    p1 = await cliente.post(url_propostas, json={"comprador_id": perto["id"], "preco_kg": "0.75"})
    p2 = await cliente.post(url_propostas, json={"comprador_id": melhor["id"], "preco_kg": "0.82"})
    assert p1.status_code == p2.status_code == 201

    repetida = await cliente.post(
        url_propostas, json={"comprador_id": perto["id"], "preco_kg": "0.9"}
    )
    assert repetida.status_code == 409
    material_errado = await cliente.post(
        url_propostas, json={"comprador_id": so_vidro["id"], "preco_kg": "0.9"}
    )
    assert material_errado.status_code == 422

    listadas = (await cliente.get(url_propostas)).json()
    assert [p["preco_kg"] for p in listadas] == ["0.8200", "0.7500"]  # melhor preço primeiro

    # 3) aceite: vencedora ACEITA, demais RECUSADAS, oferta ACEITA
    aceite = await cliente.post(f"{url_propostas}/{p2.json()['id']}/aceitar")
    assert aceite.status_code == 200
    assert aceite.json()["status"] == "ACEITA"
    status = {p["comprador_id"]: p["status"] for p in (await cliente.get(url_propostas)).json()}
    assert status == {melhor["id"]: "ACEITA", perto["id"]: "RECUSADA"}
    oferta = (await cliente.get(f"/ofertas/{oferta['id']}")).json()
    assert oferta["status"] == "ACEITA"
    assert oferta["proposta_aceita_id"] == p2.json()["id"]

    de_novo = await cliente.post(f"{url_propostas}/{p1.json()['id']}/aceitar")
    assert de_novo.status_code == 409
    fechada = await cliente.post(
        url_propostas, json={"comprador_id": no_rio["id"], "preco_kg": "1"}
    )
    assert fechada.status_code == 409

    # 4) segunda oferta fechada com o mesmo comprador -> rota com 2 paradas
    oferta2 = await criar_oferta_aberta(
        cliente, recursos, gerador["id"], cep="04538-133", quantidade_kg="800"
    )
    p3 = await cliente.post(
        f"/ofertas/{oferta2['id']}/propostas",
        json={"comprador_id": melhor["id"], "preco_kg": "0.7"},
    )
    await cliente.post(f"/ofertas/{oferta2['id']}/propostas/{p3.json()['id']}/aceitar")

    plano = await cliente.post(
        "/coletas/planejar",
        json={
            "comprador_id": melhor["id"],
            "capacidade_caminhao_kg": "5000",
            "data_prevista": "2026-12-21",
        },
    )
    assert plano.status_code == 201, plano.text
    coletas = plano.json()["coletas"]
    assert len(coletas) == 1
    coleta = coletas[0]
    assert set(coleta["rota"]) == {oferta["id"], oferta2["id"]}
    assert coleta["carga_total_kg"] == "2000.00"
    assert coleta["distancia_total_km"] > 0

    sem_pendencias = await cliente.post(
        "/coletas/planejar",
        json={
            "comprador_id": melhor["id"],
            "capacidade_caminhao_kg": "5000",
            "data_prevista": "2026-12-21",
        },
    )
    assert sem_pendencias.status_code == 422

    # 5) MTR: parceiro falha uma vez (503) e depois emite; retry transparente
    mtr = api_externa.post(f"{SIMULADOR}/mtr").mock(
        side_effect=[httpx.Response(503), httpx.Response(201, json={"numero": "MTR-2026-000001"})]
    )
    antes = await cliente.post(f"/coletas/{coleta['id']}/concluir")
    assert antes.status_code == 409  # sem MTR ainda

    coleta_id = uuid.UUID(coleta["id"])
    assert (
        await servico_coletas.emitir_mtr(recursos.sessoes, coleta_id, recursos.mtr)
        == "MTR-2026-000001"
    )
    assert mtr.calls.last.request.headers["Idempotency-Key"] == f"coleta-{coleta_id}"
    # reexecutar a tarefa não chama o parceiro de novo
    assert (
        await servico_coletas.emitir_mtr(recursos.sessoes, coleta_id, recursos.mtr)
        == "MTR-2026-000001"
    )
    assert mtr.call_count == 2

    # 6) conclusão
    concluida = await cliente.post(f"/coletas/{coleta['id']}/concluir")
    assert concluida.json()["status"] == "CONCLUIDA"
    assert (await cliente.get(f"/coletas/{coleta['id']}")).json()["numero_mtr"] == "MTR-2026-000001"
    assert (await cliente.get(f"/ofertas/{oferta['id']}")).json()["status"] == "CONCLUIDA"

    # 7) eventos do outbox -> serviço de notificações
    publicador = await publicar_tudo(recursos)
    tipos = publicador.tipos()
    for esperado in (
        "oferta.criada",
        "oferta.aberta",
        "matching.concluido",
        "proposta.recebida",
        "proposta.aceita",
        "coleta.agendada",
        "coleta.mtr_emitido",
        "coleta.concluida",
    ):
        assert esperado in tipos
    assert (
        tipos.index("oferta.criada") < tipos.index("oferta.aberta") < tipos.index("proposta.aceita")
    )

    criadas = await entregar_notificacoes(recursos, publicador.mensagens)
    assert criadas > 0
    # entrega duplicada (at-least-once) não duplica notificação
    assert await entregar_notificacoes(recursos, publicador.mensagens) == 0
    # e nada mais pendente no outbox
    assert (await publicar_tudo(recursos)).mensagens == []

    mensagens = [n["mensagem"] for n in (await cliente.get(f"/notificacoes/{melhor['id']}")).json()]
    assert any("aceita" in m for m in mensagens)
    assert any("MTR-2026-000001" in m for m in mensagens)
    mensagens_perto = [
        n["mensagem"] for n in (await cliente.get(f"/notificacoes/{perto['id']}")).json()
    ]
    assert any("outro comprador" in m for m in mensagens_perto)

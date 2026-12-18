import httpx
import pytest

from jornada.simulador import app as simulador


@pytest.fixture
async def cliente(monkeypatch: pytest.MonkeyPatch) -> httpx.AsyncClient:
    monkeypatch.setattr(simulador, "TAXA_FALHA", 0.0)
    monkeypatch.setattr(simulador, "LATENCIA_MAX_MS", 0)
    simulador._mtr_emitidos.clear()
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=simulador.app), base_url="http://s")


async def test_cotacao(cliente: httpx.AsyncClient) -> None:
    assert (await cliente.get("/saude")).json() == {"status": "ok"}
    resposta = await cliente.get("/cotacoes/papelao")
    assert resposta.status_code == 200
    assert 0.6 < float(resposta.json()["preco_kg"]) < 0.7
    assert (await cliente.get("/cotacoes/ouro")).status_code == 404


async def test_mtr_idempotente(cliente: httpx.AsyncClient) -> None:
    corpo = {"coleta_id": "c1", "residuos": [{"material": "PAPELAO"}]}
    r1 = await cliente.post("/mtr", json=corpo, headers={"Idempotency-Key": "k1"})
    r2 = await cliente.post("/mtr", json=corpo, headers={"Idempotency-Key": "k1"})
    r3 = await cliente.post("/mtr", json=corpo, headers={"Idempotency-Key": "k2"})
    assert r1.status_code == 201
    assert r1.json()["numero"] == r2.json()["numero"] != r3.json()["numero"]
    assert r1.json()["numero"].startswith("MTR-")
    sem_residuos = await cliente.post("/mtr", json={}, headers={"Idempotency-Key": "k3"})
    assert sem_residuos.status_code == 400


async def test_numeros_de_mtr_unicos_entre_reinicios(cliente: httpx.AsyncClient) -> None:
    """Regressão: o contador em memória recomeçava do 1 a cada restart do simulador."""
    corpo = {"residuos": [{"material": "PAPELAO"}]}
    numeros = set()
    for i in range(50):
        simulador._mtr_emitidos.clear()  # simula o restart (estado em memória perdido)
        r = await cliente.post("/mtr", json=corpo, headers={"Idempotency-Key": f"k{i}"})
        numeros.add(r.json()["numero"])
    assert len(numeros) == 50


async def test_falha_simulada(cliente: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(simulador, "TAXA_FALHA", 1.0)
    assert (await cliente.get("/cotacoes/PAPELAO")).status_code == 503

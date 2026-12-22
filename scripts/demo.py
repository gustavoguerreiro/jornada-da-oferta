"""Demonstração da jornada da oferta contra o ambiente rodando (docker compose up).

    make demo                                   # usa a porta escolhida pelo `make up-dev`
    uv run python scripts/demo.py               # API em http://localhost:8000
    API_URL=http://localhost:8010 uv run python scripts/demo.py

Usa APIs reais (ViaCEP e Nominatim) e o simulador de parceiros, que falha de propósito
em ~30% das chamadas. Dá para ver os retries nos logs: `docker compose logs -f worker`.
"""

import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx


def _api_do_env_dev() -> str | None:
    """API_URL gravada pelo `make up-dev` (que escolhe portas livres)."""
    arquivo = Path(__file__).resolve().parent.parent / ".env.dev"
    if arquivo.exists():
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            if linha.startswith("API_URL="):
                return linha.split("=", 1)[1].strip()
    return None


API = os.getenv("API_URL") or _api_do_env_dev() or "http://localhost:8000"
cliente = httpx.Client(base_url=API, timeout=30)


def titulo(texto: str) -> None:
    print(f"\n\033[1;32m== {texto}\033[0m")


def cnpj() -> str:
    return "".join(random.choices("0123456789", k=14))


def post(url: str, corpo: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
    resposta = cliente.post(url, json=corpo, **kw)
    if resposta.status_code >= 400:
        sys.exit(f"Erro {resposta.status_code} em POST {url}: {resposta.text}")
    dados: dict[str, Any] = resposta.json()
    return dados


def get(url: str) -> Any:
    resposta = cliente.get(url)
    resposta.raise_for_status()
    return resposta.json()


_nomes: dict[str, str] = {}


def nome(comprador_id: str) -> str:
    """Nome do comprador (execuções anteriores da demo também aparecem no ranking)."""
    if comprador_id not in _nomes:
        _nomes[comprador_id] = get(f"/compradores/{comprador_id}")["nome"]
    return _nomes[comprador_id]


def esperar(descricao: str, condicao: Any, timeout: float = 90) -> None:
    inicio = time.monotonic()
    while not condicao():
        if time.monotonic() - inicio > timeout:
            sys.exit(f"Tempo esgotado esperando: {descricao}")
        time.sleep(1)
    print(f"   ok: {descricao} ({time.monotonic() - inicio:.1f}s)")


def main() -> None:
    get("/saude/pronto")

    titulo("1. Cadastros")
    mercado = post(
        "/geradores",
        {
            "nome": "Supermercado Paulista",
            "cnpj": cnpj(),
            "email": "sustentabilidade@mercado.teste",
        },
    )
    fabrica = post(
        "/geradores",
        {"nome": "Gráfica Faria Lima", "cnpj": cnpj(), "email": "operacoes@grafica.teste"},
    )
    eco = post(
        "/compradores",
        {
            "nome": "EcoPapel Centro",
            "cnpj": cnpj(),
            "email": "compras@ecopapel.teste",
            "materiais_aceitos": ["PAPELAO", "PAPEL_BRANCO"],
            "capacidade_mensal_kg": "80000",
            "latitude": -23.5329,
            "longitude": -46.6395,
            "raio_atuacao_km": 30,
            "avaliacao": 4.8,
        },
    )
    sul = post(
        "/compradores",
        {
            "nome": "Recicla Zona Sul",
            "cnpj": cnpj(),
            "email": "compras@zonasul.teste",
            "materiais_aceitos": ["PAPELAO", "PLASTICO_PET"],
            "capacidade_mensal_kg": "30000",
            "latitude": -23.6500,
            "longitude": -46.7000,
            "raio_atuacao_km": 25,
            "avaliacao": 4.1,
        },
    )
    campinas = post(
        "/compradores",
        {
            "nome": "Campinas Recicla",
            "cnpj": cnpj(),
            "email": "compras@campinas.teste",
            "materiais_aceitos": ["PAPELAO"],
            "capacidade_mensal_kg": "90000",
            "latitude": -22.9099,
            "longitude": -47.0626,
            "raio_atuacao_km": 40,
            "avaliacao": 5.0,
        },
    )
    print("   2 geradores e 3 compradores (Campinas fica fora do raio de SP)")

    titulo("2. Ofertas publicadas (202 Accepted: o resto da jornada é assíncrono)")
    lotes = [
        (mercado, "01310-100", "1200"),  # Av. Paulista
        (fabrica, "04538-133", "800"),  # Av. Brig. Faria Lima
        (mercado, "05508-000", "1500"),  # Av. Prof. Lineu Prestes (Butantã)
        (fabrica, "01001-000", "900"),  # Praça da Sé
    ]
    ofertas = []
    for gerador, cep, kg in lotes:
        corpo = {
            "gerador_id": gerador["id"],
            "material": "PAPELAO",
            "quantidade_kg": kg,
            "preco_minimo_kg": "0.55",
            "cep": cep,
        }
        chave = f"demo-{gerador['id']}-{cep}"
        oferta = post("/ofertas", corpo, headers={"Idempotency-Key": chave})
        repetida = cliente.post("/ofertas", json=corpo, headers={"Idempotency-Key": chave})
        assert repetida.json()["id"] == oferta["id"]
        ofertas.append(oferta)
        print(
            f"   {cep}: {kg} kg -> {oferta['status']}  (reenvio com mesma Idempotency-Key: "
            f"mesma oferta, header Idempotent-Replayed={repetida.headers.get('Idempotent-Replayed')})"
        )
    invalida = post(
        "/ofertas",
        {
            "gerador_id": mercado["id"],
            "material": "PAPELAO",
            "quantidade_kg": "100",
            "preco_minimo_kg": "0.5",
            "cep": "00000-000",
        },
    )

    titulo("3. Enriquecimento (ViaCEP + Nominatim + cotação) e matching, via outbox -> Celery")
    esperar(
        "ofertas abertas",
        lambda: all(get(f"/ofertas/{o['id']}")["status"] == "ABERTA" for o in ofertas),
    )
    esperar(
        "CEP inválido rejeitado", lambda: get(f"/ofertas/{invalida['id']}")["status"] == "REJEITADA"
    )
    esperar(
        "matching calculado", lambda: all(get(f"/ofertas/{o['id']}/sugestoes") for o in ofertas)
    )
    for o in ofertas:
        atual = get(f"/ofertas/{o['id']}")
        sugestoes = get(f"/ofertas/{o['id']}/sugestoes")
        ranking = ", ".join(
            f"{nome(s['comprador_id'])} ({s['pontuacao']:.2f}, {s['distancia_km']} km)"
            for s in sugestoes
        )
        print(
            f"   {atual['logradouro']}: ({atual['latitude']:.4f}, {atual['longitude']:.4f}) "
            f"ref R$ {atual['preco_referencia_kg']}/kg | {ranking}"
        )
    print(f"   CEP 00000-000: {get(f'/ofertas/{invalida["id"]}')['motivo_rejeicao']}")

    titulo("4. Propostas")
    vencedoras = []
    for o in ofertas:
        a = post(f"/ofertas/{o['id']}/propostas", {"comprador_id": eco["id"], "preco_kg": "0.78"})
        post(f"/ofertas/{o['id']}/propostas", {"comprador_id": sul["id"], "preco_kg": "0.71"})
        vencedoras.append(a)
    baixa = cliente.post(
        f"/ofertas/{ofertas[0]['id']}/propostas",
        json={"comprador_id": campinas["id"], "preco_kg": "0.40"},
    )
    print(
        f"   8 propostas criadas; lance abaixo do mínimo -> {baixa.status_code}: {baixa.json()['mensagem']}"
    )

    titulo("5. Aceite concorrente: dois cliques simultâneos na mesma oferta")
    alvo = ofertas[0]
    propostas_alvo = get(f"/ofertas/{alvo['id']}/propostas")

    def aceitar(p: dict[str, Any]) -> int:
        with httpx.Client(base_url=API, timeout=30) as c:
            return c.post(f"/ofertas/{alvo['id']}/propostas/{p['id']}/aceitar").status_code

    with ThreadPoolExecutor(2) as pool:
        codigos = list(pool.map(aceitar, propostas_alvo))
    print(f"   respostas: {sorted(codigos)}  (exatamente um 200; o outro recebe 409)")
    vencedora = next(p for p in get(f"/ofertas/{alvo['id']}/propostas") if p["status"] == "ACEITA")
    comprador_alvo = vencedora["comprador_id"]
    print(f"   venceu: {nome(comprador_alvo)}")

    for o, p in zip(ofertas[1:], vencedoras[1:], strict=True):
        if comprador_alvo == eco["id"]:
            post(f"/ofertas/{o['id']}/propostas/{p['id']}/aceitar")
        else:
            ps = get(f"/ofertas/{o['id']}/propostas")
            post(
                f"/ofertas/{o['id']}/propostas/{next(x for x in ps if x['comprador_id'] == comprador_alvo)['id']}/aceitar"
            )
    print(f"   demais ofertas fechadas com {nome(comprador_alvo)}")

    titulo("6. Roteirização (Clarke-Wright + 2-opt), caminhão de 3.000 kg")
    plano = post(
        "/coletas/planejar",
        {
            "comprador_id": comprador_alvo,
            "capacidade_caminhao_kg": "3000",
            "data_prevista": (date.today() + timedelta(days=2)).isoformat(),
        },
    )
    enderecos = {o["id"]: get(f"/ofertas/{o['id']}")["logradouro"] for o in ofertas}
    for i, coleta in enumerate(plano["coletas"], 1):
        rota = " -> ".join(enderecos[x] for x in coleta["rota"])
        print(
            f"   caminhão {i}: depósito -> {rota} -> depósito | "
            f"{coleta['carga_total_kg']} kg, {coleta['distancia_total_km']} km"
        )

    titulo("7. Emissão de MTR no parceiro (instável: retries com backoff)")
    esperar(
        "MTRs emitidos",
        lambda: all(
            get(f"/coletas/{c['id']}")["status"] == "MTR_EMITIDO" for c in plano["coletas"]
        ),
        timeout=180,
    )
    for c in plano["coletas"]:
        print(f"   coleta {c['id'][:8]}: {get(f'/coletas/{c["id"]}')['numero_mtr']}")
        post(f"/coletas/{c['id']}/concluir")
    print("   coletas concluídas")

    titulo("8. Notificações (microsserviço consumindo eventos do RabbitMQ)")
    time.sleep(4)  # relay do outbox + consumo
    for pessoa, rotulo in (
        (comprador_alvo, nome(comprador_alvo)),
        (mercado["id"], mercado["nome"]),
    ):
        print(f"   {rotulo}:")
        for n in reversed(get(f"/notificacoes/{pessoa}")[:8]):
            print(f"     [{n['tipo_evento']}] {n['mensagem']}")

    titulo(f"Fim! Explore em {API}/docs e no painel do RabbitMQ (http://localhost:15672)")


if __name__ == "__main__":
    main()

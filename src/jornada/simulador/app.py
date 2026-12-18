"""Simulador de parceiros externos (bolsa de cotações e emissor de MTR).

Imita o comportamento de APIs de terceiros "de verdade": latência variável e falhas
intermitentes (503), configuráveis por variável de ambiente. Assim dá para ver, rodando
localmente, o retry com backoff, a idempotência e o circuit breaker em ação.

Execução: uvicorn jornada.simulador.app:app --port 8081
"""

import asyncio
import os
import random
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, Header, HTTPException

TAXA_FALHA = float(os.getenv("SIMULADOR_TAXA_FALHA", "0.2"))
LATENCIA_MAX_MS = int(os.getenv("SIMULADOR_LATENCIA_MAX_MS", "300"))

PRECOS_BASE_KG: dict[str, Decimal] = {
    "PAPELAO": Decimal("0.65"),
    "PAPEL_BRANCO": Decimal("0.90"),
    "PLASTICO_PET": Decimal("2.40"),
    "PLASTICO_PEAD": Decimal("2.10"),
    "ALUMINIO": Decimal("7.80"),
    "SUCATA_FERROSA": Decimal("0.85"),
    "VIDRO": Decimal("0.15"),
    "OLEO_COZINHA": Decimal("2.00"),
}

app = FastAPI(title="Simulador de parceiros", version="0.1.0")
_mtr_emitidos: dict[str, dict[str, Any]] = {}


async def _comportamento_de_rede() -> None:
    await asyncio.sleep(random.uniform(0, LATENCIA_MAX_MS) / 1000)
    if random.random() < TAXA_FALHA:
        raise HTTPException(status_code=503, detail="Parceiro instável (falha simulada)")


@app.get("/saude")
async def saude() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/cotacoes/{material}")
async def cotacao(material: str) -> dict[str, Any]:
    await _comportamento_de_rede()
    base = PRECOS_BASE_KG.get(material.upper())
    if base is None:
        raise HTTPException(status_code=404, detail="Material sem cotação")
    variacao = Decimal(str(round(random.uniform(-0.05, 0.05), 4)))
    return {
        "material": material.upper(),
        "preco_kg": str((base * (1 + variacao)).quantize(Decimal("0.0001"))),
        "atualizado_em": datetime.now(UTC).isoformat(),
    }


@app.post("/mtr", status_code=201)
async def emitir_mtr(
    dados: dict[str, Any], idempotency_key: str = Header(alias="Idempotency-Key")
) -> dict[str, Any]:
    # Idempotência ANTES da falha simulada: um retry recebe o mesmo número.
    if idempotency_key in _mtr_emitidos:
        return _mtr_emitidos[idempotency_key]
    await _comportamento_de_rede()
    if not dados.get("residuos"):
        raise HTTPException(status_code=400, detail="MTR sem resíduos")
    registro = {
        # Número globalmente único, como num emissor real. (Um contador em memória
        # recomeçava do 1 a cada restart do simulador e colidia com MTRs já gravados.)
        "numero": f"MTR-{datetime.now(UTC):%Y}-{secrets.token_hex(4).upper()}",
        "emitido_em": datetime.now(UTC).isoformat(),
        "coleta_id": dados.get("coleta_id"),
    }
    _mtr_emitidos[idempotency_key] = registro
    return registro

"""Health checks: liveness (processo vivo) e readiness (dependências respondendo)."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from jornada.api.dependencias import RecursosDep

router = APIRouter(prefix="/saude", tags=["saúde"])


@router.get("/vivo")
async def vivo() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/pronto")
async def pronto(recursos: RecursosDep) -> JSONResponse:
    verificacoes: dict[str, str] = {}
    try:
        async with recursos.engine.connect() as conexao:
            await conexao.execute(text("SELECT 1"))
        verificacoes["postgres"] = "ok"
    except Exception as exc:  # pragma: no cover - depende de falha real de infraestrutura
        verificacoes["postgres"] = f"erro: {exc.__class__.__name__}"
    try:
        await recursos.redis.ping()
        verificacoes["redis"] = "ok"
    except Exception as exc:  # pragma: no cover
        verificacoes["redis"] = f"erro: {exc.__class__.__name__}"

    saudavel = all(v == "ok" for v in verificacoes.values())
    return JSONResponse(
        {"status": "ok" if saudavel else "degradado", "dependencias": verificacoes},
        status_code=200 if saudavel else 503,
    )

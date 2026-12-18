"""Dependências do FastAPI."""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from jornada.recursos import Recursos


def obter_recursos(request: Request) -> Recursos:
    recursos: Recursos = request.app.state.recursos
    return recursos


RecursosDep = Annotated[Recursos, Depends(obter_recursos)]


async def obter_sessao(recursos: RecursosDep) -> AsyncIterator[AsyncSession]:
    """Uma sessão por requisição. Os serviços abrem e fecham as próprias transações."""
    async with recursos.sessoes() as sessao:
        yield sessao


SessaoDep = Annotated[AsyncSession, Depends(obter_sessao)]


async def executar_idempotente(
    recursos: Recursos,
    escopo: str,
    chave: str | None,
    corpo: Any,
    executar: Callable[[], Awaitable[Any]],
    status_code: int,
) -> JSONResponse:
    """Executa a operação respeitando o header Idempotency-Key, se enviado."""
    if not chave:
        return JSONResponse(jsonable_encoder(await executar()), status_code=status_code)

    hash_corpo = recursos.idempotencia.hash_corpo(corpo)
    salvo = await recursos.idempotencia.iniciar(escopo, chave, hash_corpo)
    if salvo is not None:
        return JSONResponse(
            salvo["corpo"], status_code=salvo["status"], headers={"Idempotent-Replayed": "true"}
        )
    try:
        resultado = jsonable_encoder(await executar())
    except Exception:
        await recursos.idempotencia.liberar(escopo, chave)
        raise
    await recursos.idempotencia.concluir(
        escopo, chave, hash_corpo, {"status": status_code, "corpo": resultado}
    )
    return JSONResponse(resultado, status_code=status_code)

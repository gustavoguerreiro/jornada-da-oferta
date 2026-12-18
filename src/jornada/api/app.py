"""Aplicação FastAPI."""

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from jornada.api.rotas import cadastros, coletas, ofertas, saude
from jornada.config import Configuracoes, obter_configuracoes
from jornada.dominio import ErroDominio
from jornada.integracoes.http import ErroIntegracao
from jornada.logs import configurar_logs, id_requisicao
from jornada.recursos import Recursos, abrir_recursos

logger = logging.getLogger(__name__)


def criar_app(config: Configuracoes | None = None, recursos: Recursos | None = None) -> FastAPI:
    """Factory da aplicação. Nos testes, `recursos` já vem montado (com banco de teste)."""
    config = config or obter_configuracoes()
    configurar_logs(config.nivel_log)

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
        if recursos is not None:
            app.state.recursos = recursos
            yield
            return
        async with abrir_recursos(config) as rec:
            app.state.recursos = rec
            yield

    app = FastAPI(
        title="Jornada da Oferta",
        description=(
            "Marketplace de resíduos recicláveis: publicação de ofertas, matching com "
            "compradores, propostas, aceite transacional, roteirização de coletas e MTR."
        ),
        version="0.1.0",
        lifespan=ciclo_de_vida,
    )

    @app.middleware("http")
    async def contexto_requisicao(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = id_requisicao.set(rid)
        inicio = time.perf_counter()
        try:
            resposta = await call_next(request)
        finally:
            id_requisicao.reset(token)
        duracao_ms = (time.perf_counter() - inicio) * 1000
        resposta.headers["X-Request-ID"] = rid
        logger.info(
            "%s %s -> %s (%.1f ms)",
            request.method,
            request.url.path,
            resposta.status_code,
            duracao_ms,
        )
        return resposta

    @app.exception_handler(ErroDominio)
    async def erro_dominio(_: Request, exc: ErroDominio) -> JSONResponse:
        return JSONResponse(
            {"codigo": exc.codigo, "mensagem": exc.mensagem}, status_code=exc.status_http
        )

    @app.exception_handler(ErroIntegracao)
    async def erro_integracao(_: Request, exc: ErroIntegracao) -> JSONResponse:
        logger.warning("Integração indisponível: %s", exc)
        return JSONResponse(
            {"codigo": "integracao_indisponivel", "mensagem": "Serviço parceiro indisponível."},
            status_code=503,
        )

    for modulo in (saude, cadastros, ofertas, coletas):
        app.include_router(modulo.router)
    if recursos is not None:
        # Recursos injetados (testes): disponíveis mesmo sem rodar o lifespan.
        app.state.recursos = recursos
    return app

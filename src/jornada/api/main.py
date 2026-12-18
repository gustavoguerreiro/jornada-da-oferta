"""Ponto de entrada ASGI: uvicorn jornada.api.main:app"""

from jornada.api.app import criar_app

app = criar_app()

"""Atalhos para conduzir a jornada nos testes sem RabbitMQ/Celery.

Os mesmos serviços que as tarefas Celery chamam são executados aqui diretamente.
"""

import uuid
from typing import Any

import httpx

from jornada.eventos import publicar_pendentes
from jornada.recursos import Recursos
from jornada.servicos import ofertas as servico_ofertas
from jornada.servicos.notificacoes import processar_evento


class PublicadorMemoria:
    def __init__(self, falhar_em: int | None = None) -> None:
        self.mensagens: list[dict[str, Any]] = []
        self._falhar_em = falhar_em

    def publicar(self, tipo: str, mensagem: dict[str, Any]) -> None:
        if self._falhar_em is not None and len(self.mensagens) == self._falhar_em:
            raise ConnectionError("broker fora do ar")
        self.mensagens.append(mensagem)

    def tipos(self) -> list[str]:
        return [m["tipo"] for m in self.mensagens]


async def publicar_tudo(recursos: Recursos) -> PublicadorMemoria:
    pub = PublicadorMemoria()
    await publicar_pendentes(recursos.sessoes, pub)
    return pub


async def entregar_notificacoes(recursos: Recursos, mensagens: list[dict[str, Any]]) -> int:
    total = 0
    for m in mensagens:
        async with recursos.sessoes() as sessao:
            total += await processar_evento(sessao, m)
    return total


async def criar_oferta_aberta(
    cliente: httpx.AsyncClient, recursos: Recursos, gerador_id: str, **extra: Any
) -> dict[str, Any]:
    corpo = {
        "gerador_id": gerador_id,
        "material": "PAPELAO",
        "quantidade_kg": "1200",
        "preco_minimo_kg": "0.60",
        "cep": "01310-100",
        **extra,
    }
    resposta = await cliente.post("/ofertas", json=corpo)
    assert resposta.status_code == 202, resposta.text
    oferta_id = uuid.UUID(resposta.json()["id"])
    await servico_ofertas.enriquecer_oferta(
        recursos.sessoes, oferta_id, recursos.enderecos, recursos.cotacao
    )
    async with recursos.sessoes() as sessao:
        await servico_ofertas.calcular_matching(sessao, oferta_id, recursos.config.matching_top_k)
    dados: dict[str, Any] = (await cliente.get(f"/ofertas/{oferta_id}")).json()
    return dados

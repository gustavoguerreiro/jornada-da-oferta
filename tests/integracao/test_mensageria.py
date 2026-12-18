"""Tarefas Celery, publicação no RabbitMQ e consumidor de notificações.

Usa o transporte em memória do kombu ("memory://") no lugar do RabbitMQ: a topologia
(exchange topic, filas, bindings, DLX) é exercitada sem precisar de broker no teste.
Os testes são síncronos de propósito, como roda o worker de verdade (asyncio.run por tarefa).
"""

import uuid
from collections.abc import Iterator
from decimal import Decimal
from functools import partial
from typing import Any
from unittest.mock import MagicMock

import pytest
import respx
from kombu import Connection, Consumer, Exchange, Queue

from jornada.config import Configuracoes, obter_configuracoes
from jornada.dominio import Material
from jornada.esquemas import GeradorCriar, OfertaCriar
from jornada.notificacoes.consumidor import ConsumidorNotificacoes, montar_filas
from jornada.recursos import Recursos
from jornada.servicos import cadastros
from jornada.servicos import ofertas as servico_ofertas
from jornada.worker import tarefas
from jornada.worker.publicador import PublicadorRabbit
from tests.conftest import BRASILAPI, SIMULADOR, VIACEP, cnpj_aleatorio, mockar_cep, mockar_cotacao

pytestmark = pytest.mark.integracao


@pytest.fixture
def ambiente_worker(
    monkeypatch: pytest.MonkeyPatch, config: Configuracoes, banco_limpo: None, redis: Any
) -> Iterator[Configuracoes]:
    variaveis = {
        "JORNADA_DATABASE_URL": config.database_url,
        "JORNADA_REDIS_URL": config.redis_url,
        "JORNADA_RABBITMQ_URL": "memory://",
        "JORNADA_VIACEP_URL": VIACEP,
        "JORNADA_BRASILAPI_URL": BRASILAPI,
        "JORNADA_SIMULADOR_URL": SIMULADOR,
    }
    for chave, valor in variaveis.items():
        monkeypatch.setenv(chave, valor)
    obter_configuracoes.cache_clear()
    yield obter_configuracoes()
    obter_configuracoes.cache_clear()


async def _criar_oferta(r: Recursos) -> uuid.UUID:
    async with r.sessoes() as sessao:
        gerador = await cadastros.criar_gerador(
            sessao, GeradorCriar(nome="Fábrica", cnpj=cnpj_aleatorio(), email="x@y.co")
        )
    async with r.sessoes() as sessao:
        oferta = await servico_ofertas.criar_oferta(
            sessao,
            OfertaCriar(
                gerador_id=gerador.id,
                material=Material.PAPELAO,
                quantidade_kg=Decimal(100),
                preco_minimo_kg=Decimal("0.5"),
                cep="01310100",
            ),
            dias_validade=10,
        )
    return oferta.id


def test_tarefas_e_relay(ambiente_worker: Configuracoes, monkeypatch: pytest.MonkeyPatch) -> None:
    with respx.mock(assert_all_called=False) as api:
        mockar_cep(api)
        mockar_cotacao(api)
        oferta_id = tarefas.executar(_criar_oferta)

        # Uma fila "espiã" ligada ao exchange recebe o que o relay publicar.
        exchange = Exchange(ambiente_worker.exchange_eventos, type="topic", durable=True)
        espia = Queue("espia", exchange, routing_key="oferta.#")
        disparos: list[str] = []
        monkeypatch.setattr(tarefas, "disparar_gatilhos", lambda tipo, _m: disparos.append(tipo))

        with Connection("memory://") as conexao:
            espia(conexao.default_channel).declare()
            assert tarefas.publicar_eventos_outbox.apply().get() == 1
            mensagem = espia(conexao.default_channel).get(no_ack=True)
            assert mensagem is not None
            assert mensagem.payload["tipo"] == "oferta.criada"
            assert mensagem.payload["dados"]["oferta_id"] == str(oferta_id)
        assert disparos == ["oferta.criada"]

        assert tarefas.enriquecer_oferta.apply(args=[str(oferta_id)]).get() == "ABERTA"
        assert tarefas.enriquecer_oferta.apply(args=[str(oferta_id)]).get() is None  # idempotente
        assert tarefas.calcular_matching.apply(args=[str(oferta_id)]).get() == []


def test_emitir_mtr_tarefa_coleta_inexistente(ambiente_worker: Configuracoes) -> None:
    resultado = tarefas.emitir_mtr.apply(args=[str(uuid.uuid4())])
    assert resultado.failed()


def test_disparar_gatilhos(monkeypatch: pytest.MonkeyPatch) -> None:
    falsos = {nome: MagicMock() for nome in tarefas.GATILHOS}
    monkeypatch.setattr(tarefas, "GATILHOS", falsos)
    evento = str(uuid.uuid4())
    tarefas.disparar_gatilhos(
        "coleta.agendada", {"evento_id": evento, "dados": {"coleta_id": "c1"}}
    )
    tarefas.disparar_gatilhos("proposta.aceita", {"evento_id": evento, "dados": {}})
    falsos["coleta.agendada"].apply_async.assert_called_once_with(
        args=["c1"], task_id=f"coleta.agendada:{evento}"
    )
    falsos["oferta.criada"].apply_async.assert_not_called()


def test_publicador_chama_gancho_apos_publicar() -> None:
    chamadas: list[str] = []
    with PublicadorRabbit("memory://", "teste.eventos", lambda t, _m: chamadas.append(t)) as pub:
        pub.publicar("oferta.criada", {"evento_id": "e1"})
    assert chamadas == ["oferta.criada"]


# ---------------------------------------------------------------- consumidor de notificações
class MensagemFalsa:
    def __init__(self, redelivered: bool = False) -> None:
        self.delivery_info = {"redelivered": redelivered}
        self.ack = MagicMock()
        self.requeue = MagicMock()
        self.reject = MagicMock()


def test_topologia_de_filas(config: Configuracoes) -> None:
    fila, dlq = montar_filas(config)
    assert {b.routing_key for b in fila.bindings} == {
        "oferta.*",
        "proposta.*",
        "matching.*",
        "coleta.*",
    }
    assert fila.queue_arguments == {"x-dead-letter-exchange": "jornada.eventos.dlx"}
    assert dlq.exchange.type == "fanout"


def test_consumidor_processa_e_trata_erros(config: Configuracoes, banco_limpo: None) -> None:
    with Connection("memory://") as conexao:
        consumidor = ConsumidorNotificacoes(conexao, config)
        try:
            canal = conexao.channel()
            consumidores = consumidor.get_consumers(partial(Consumer, canal), canal)
            assert consumidores[0].queues[0].name == "notificacoes.eventos"

            evento = {
                "evento_id": str(uuid.uuid4()),
                "tipo": "proposta.recebida",
                "dados": {"gerador_id": str(uuid.uuid4()), "preco_kg": "0.8"},
            }
            ok = MensagemFalsa()
            consumidor.ao_receber(evento, ok)
            ok.ack.assert_called_once()

            duplicada = MensagemFalsa()
            consumidor.ao_receber(evento, duplicada)
            duplicada.ack.assert_called_once()  # idempotente: ack sem duplicar

            ignorado = MensagemFalsa()
            consumidor.ao_receber(
                {"evento_id": str(uuid.uuid4()), "tipo": "oferta.criada", "dados": {}}, ignorado
            )
            ignorado.ack.assert_called_once()

            quebrada = {"evento_id": "nao-e-uuid", "tipo": "proposta.recebida", "dados": {}}
            primeira = MensagemFalsa(redelivered=False)
            consumidor.ao_receber(quebrada, primeira)
            primeira.requeue.assert_called_once()

            reentrega = MensagemFalsa(redelivered=True)
            consumidor.ao_receber(quebrada, reentrega)
            reentrega.reject.assert_called_once_with(requeue=False)  # -> DLQ
        finally:
            consumidor.encerrar()

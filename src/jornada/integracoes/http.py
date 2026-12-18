"""Cliente HTTP resiliente para integrações externas.

- Timeout explícito em toda chamada (nunca esperar para sempre por um parceiro).
- Retry com backoff exponencial + jitter, só para erros transitórios
  (falha de rede, 5xx, 429). Erros 4xx são permanentes e não são repetidos.
- Circuit breaker por integração: depois de N falhas seguidas o circuito "abre" e as
  chamadas falham imediatamente durante um tempo, protegendo o parceiro e os nossos workers.
"""

import logging
import time
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

logger = logging.getLogger(__name__)

USER_AGENT = "jornada-da-oferta/0.1 (projeto de estudo)"


class ErroIntegracao(Exception):
    """Falha transitória: vale tentar de novo mais tarde (o Celery faz o retry da tarefa)."""


class ErroIntegracaoPermanente(Exception):
    """Falha que não se resolve tentando de novo (ex.: 400 do parceiro)."""


class CircuitoAberto(ErroIntegracao):
    pass


class DisjuntorCircuito:
    def __init__(self, nome: str, limite_falhas: int = 5, tempo_aberto_s: float = 30.0) -> None:
        self.nome = nome
        self.limite_falhas = limite_falhas
        self.tempo_aberto_s = tempo_aberto_s
        self._falhas = 0
        self._aberto_ate = 0.0

    def verificar(self) -> None:
        if self._falhas >= self.limite_falhas and time.monotonic() < self._aberto_ate:
            raise CircuitoAberto(f"Circuito '{self.nome}' aberto: integração indisponível.")
        # Passado o tempo, deixa uma chamada passar ("meio-aberto").

    def registrar_sucesso(self) -> None:
        self._falhas = 0

    def registrar_falha(self) -> None:
        self._falhas += 1
        if self._falhas >= self.limite_falhas:
            self._aberto_ate = time.monotonic() + self.tempo_aberto_s
            logger.warning("Circuito '%s' aberto por %ss", self.nome, self.tempo_aberto_s)


# Um disjuntor por integração e por processo. O estado precisa sobreviver entre tarefas
# do Celery (cada uma cria o próprio cliente HTTP), por isso fica em nível de módulo.
_DISJUNTORES: dict[str, DisjuntorCircuito] = {}


def obter_disjuntor(nome: str) -> DisjuntorCircuito:
    return _DISJUNTORES.setdefault(nome, DisjuntorCircuito(nome))


class _Transitorio(Exception):
    def __init__(self, resposta: httpx.Response | None, causa: Exception | None = None) -> None:
        super().__init__(str(causa) if causa else f"HTTP {resposta and resposta.status_code}")
        self.resposta = resposta


class ClienteIntegracao:
    def __init__(
        self,
        cliente: httpx.AsyncClient,
        nome: str,
        tentativas: int = 3,
        espera_inicial_s: float = 0.2,
        disjuntor: DisjuntorCircuito | None = None,
    ) -> None:
        self._cliente = cliente
        self.nome = nome
        self._tentativas = tentativas
        self._espera_inicial = espera_inicial_s
        self.disjuntor = disjuntor or obter_disjuntor(nome)

    async def requisitar(self, metodo: str, url: str, **kwargs: Any) -> httpx.Response:
        self.disjuntor.verificar()
        try:
            async for tentativa in AsyncRetrying(
                stop=stop_after_attempt(self._tentativas),
                wait=wait_exponential_jitter(
                    multiplier=self._espera_inicial, max=2.0, jitter=self._espera_inicial
                ),
                retry=retry_if_exception_type(_Transitorio),
                reraise=True,
            ):
                with tentativa:
                    resposta = await self._uma_tentativa(metodo, url, **kwargs)
        except _Transitorio as exc:
            self.disjuntor.registrar_falha()
            raise ErroIntegracao(f"{self.nome}: falha transitória após retries ({exc})") from exc

        self.disjuntor.registrar_sucesso()
        if resposta.status_code >= 400:
            raise ErroIntegracaoPermanente(
                f"{self.nome}: HTTP {resposta.status_code} - {resposta.text[:200]}"
            )
        return resposta

    async def _uma_tentativa(self, metodo: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            resposta = await self._cliente.request(metodo, url, **kwargs)
        except httpx.TransportError as exc:  # timeout, conexão recusada, DNS...
            logger.info("%s: erro de rede em %s %s: %s", self.nome, metodo, url, exc)
            raise _Transitorio(None, exc) from exc
        if resposta.status_code >= 500 or resposta.status_code == 429:
            logger.info("%s: HTTP %s em %s %s", self.nome, resposta.status_code, metodo, url)
            raise _Transitorio(resposta)
        return resposta


def criar_cliente_http(timeout_s: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_s),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )

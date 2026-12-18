"""Usos do Redis: cache-aside, idempotência de requisições e rate limiting."""

import asyncio
import hashlib
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from redis.asyncio import Redis

from jornada.dominio import Conflito, LimiteExcedido

AUSENTE = "__ausente__"  # marcador de cache negativo (ex.: CEP que não existe)


class Cache:
    """Cache-aside com serialização JSON e suporte a cache negativo."""

    def __init__(self, redis: Redis, prefixo: str = "cache") -> None:
        self._redis = redis
        self._prefixo = prefixo

    def _chave(self, chave: str) -> str:
        return f"{self._prefixo}:{chave}"

    async def obter_ou_calcular(
        self,
        chave: str,
        ttl: int,
        calcular: Callable[[], Awaitable[Any]],
        ttl_negativo: int | None = None,
    ) -> Any:
        """Lê do cache; em caso de miss, calcula, grava com TTL e devolve.

        Se `calcular` devolver None e `ttl_negativo` for informado, o "não existe" também
        fica em cache. Isso evita martelar a API externa com o mesmo CEP inválido.
        """
        bruto = await self._redis.get(self._chave(chave))
        if bruto is not None:
            texto = bruto.decode() if isinstance(bruto, bytes) else bruto
            return None if texto == AUSENTE else json.loads(texto)

        valor = await calcular()
        if valor is None:
            if ttl_negativo:
                await self._redis.set(self._chave(chave), AUSENTE, ex=ttl_negativo)
            return None
        await self._redis.set(self._chave(chave), json.dumps(valor, default=str), ex=ttl)
        return valor

    async def invalidar(self, chave: str) -> None:
        await self._redis.delete(self._chave(chave))


PROCESSANDO = "__processando__"


class Idempotencia:
    """Garante que a mesma requisição (mesma Idempotency-Key) produza efeito uma única vez.

    Fluxo:
    - SET NX "processando": só a primeira requisição consegue a chave.
    - Uma repetição durante o processamento recebe 409; depois de concluída, recebe a mesma
      resposta salva (replay).
    - Se o processamento falhar, a chave é liberada para o cliente tentar de novo.
    A chave fica associada ao hash do corpo: reutilizá-la com outro payload é erro (422).
    """

    def __init__(self, redis: Redis, ttl: int) -> None:
        self._redis = redis
        self._ttl = ttl

    @staticmethod
    def _chave(escopo: str, chave: str) -> str:
        return f"idem:{escopo}:{chave}"

    @staticmethod
    def hash_corpo(corpo: Any) -> str:
        return hashlib.sha256(json.dumps(corpo, sort_keys=True, default=str).encode()).hexdigest()

    async def iniciar(self, escopo: str, chave: str, hash_corpo: str) -> dict[str, Any] | None:
        """Devolve a resposta salva (replay) ou None se esta requisição deve ser processada."""
        k = self._chave(escopo, chave)
        marcador = json.dumps({"estado": PROCESSANDO, "hash": hash_corpo})
        if await self._redis.set(k, marcador, nx=True, ex=self._ttl):
            return None

        bruto = await self._redis.get(k)
        if bruto is None:  # expirou entre o SET e o GET: tratamos como nova tentativa
            return await self.iniciar(escopo, chave, hash_corpo)
        salvo = json.loads(bruto)
        if salvo["hash"] != hash_corpo:
            raise Conflito("Idempotency-Key reutilizada com um corpo de requisição diferente.")
        if salvo["estado"] == PROCESSANDO:
            raise Conflito("Requisição com esta Idempotency-Key ainda está em processamento.")
        resposta: dict[str, Any] = salvo["resposta"]
        return resposta

    async def concluir(
        self, escopo: str, chave: str, hash_corpo: str, resposta: dict[str, Any]
    ) -> None:
        dados = {"estado": "concluido", "hash": hash_corpo, "resposta": resposta}
        await self._redis.set(
            self._chave(escopo, chave), json.dumps(dados, default=str), ex=self._ttl
        )

    async def liberar(self, escopo: str, chave: str) -> None:
        await self._redis.delete(self._chave(escopo, chave))


class LimitadorTaxa:
    """Rate limiting por janela deslizante (sliding window log) com sorted set.

    Cada requisição é um membro com score = timestamp. A cada chamada, numa transação
    (MULTI/EXEC): remove os membros fora da janela, adiciona o atual, conta e renova o TTL.
    É mais justo que a janela fixa, que deixa passar o dobro do limite na virada do minuto.
    """

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def verificar(self, identificador: str, limite: int, janela_segundos: int) -> None:
        agora = time.time()
        chave = f"rate:{identificador}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(chave, 0, agora - janela_segundos)
            pipe.zadd(chave, {f"{agora}:{uuid.uuid4().hex}": agora})
            pipe.zcard(chave)
            pipe.expire(chave, janela_segundos)
            _, _, total, _ = await pipe.execute()
        if total > limite:
            raise LimiteExcedido(
                f"Limite de {limite} requisições a cada {janela_segundos}s excedido."
            )


class Espacador:
    """Garante um intervalo mínimo entre chamadas a um recurso, entre TODOS os processos.

    Diferente do LimitadorTaxa (que recusa o excesso), aqui a chamada espera a vez. Serve
    para respeitar a política de uso de APIs públicas (ex.: Nominatim, 1 req/s) mesmo com
    vários workers Celery em paralelo. Usa SET NX PX: quem consegue a chave pode chamar,
    e a chave expira sozinha depois do intervalo.
    """

    def __init__(self, redis: Redis, espera_s: float = 0.05) -> None:
        self._redis = redis
        self._espera_s = espera_s

    async def aguardar(self, recurso: str, intervalo_ms: int, timeout_s: float = 10.0) -> None:
        chave = f"espacador:{recurso}"
        limite = time.monotonic() + timeout_s
        while not await self._redis.set(chave, "1", nx=True, px=intervalo_ms):
            if time.monotonic() > limite:
                raise TimeoutError(f"Tempo esgotado esperando a vez de chamar {recurso}.")
            await asyncio.sleep(self._espera_s)

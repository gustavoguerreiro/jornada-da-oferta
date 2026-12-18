# 0004 · Celery executando código assíncrono

**Status:** aceita

## Contexto
A API é assíncrona (FastAPI + SQLAlchemy async + asyncpg + httpx + redis.asyncio). O Celery
executa tarefas de forma síncrona. Duplicar a camada de serviço numa versão síncrona
dobraria o código e os testes.

## Decisão
Os serviços são escritos **uma vez, em async**. Cada tarefa Celery roda o serviço com
`asyncio.run(...)`, abrindo os recursos (engine, Redis, cliente HTTP) dentro do próprio
event loop e com **`NullPool`** no SQLAlchemy.

Motivo do `NullPool`: conexões asyncpg ficam presas ao event loop que as criou. Um pool
global reaproveitaria, na tarefa seguinte, uma conexão de um loop já fechado.

O serviço de notificações (consumidor kombu, de longa duração) mantém **um** event loop
persistente e um pool normal, porque ali o loop nunca muda.

## Alternativas
- Reescrever em sync para o worker: duplicação.
- Trocar Celery por um framework async (arq, Dramatiq com asyncio, Taskiq): a vaga pede
  Celery, e ele tem o ecossistema mais maduro (beat, retries, roteamento, monitoramento).

## Consequências
- Custo de abrir conexões por tarefa (alguns ms), irrelevante perto da latência das APIs
  externas. Com muito volume, PgBouncer na frente do Postgres resolve.
- O estado que precisa sobreviver entre tarefas (circuit breaker) fica em nível de módulo,
  por processo.

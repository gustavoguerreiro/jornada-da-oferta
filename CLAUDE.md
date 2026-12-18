# Instruções para assistentes de IA (e para pessoas novas no time)

## Comandos
- Instalar: `uv sync`
- Testes: `uv run pytest --cov` (sobe Postgres/Redis com testcontainers; precisa do Docker)
- Lint/tipos: `uv run ruff check . && uv run ruff format --check . && uv run mypy`
- Ambiente completo: `docker compose up -d --build` e depois `uv run python scripts/demo.py`
- Nova migração: `uv run alembic revision --autogenerate -m "descricao"`. **Revise o arquivo
  gerado** (FKs circulares, índices parciais) e teste `upgrade`/`downgrade`.

## Convenções
- Código, nomes, mensagens e docs em **português**. Identificadores sem acento.
- Camadas: `dominio`/`algoritmos` (puro, sem I/O) → `servicos` (casos de uso) → `api`/`worker`
  (adaptadores). Regra de negócio nunca fica em rota HTTP ou tarefa Celery.
- Cada função de `servicos/` abre e fecha a **própria transação** (`async with sessao.begin()`).
- **Nunca** fazer chamada HTTP externa dentro de transação com lock. Leia, saia da
  transação, chame a API e reabra uma transação curta conferindo o estado de novo.
- Mudou estado de negócio? Registre o evento com `registrar_evento(...)` **na mesma
  transação** (outbox). Não publique no RabbitMQ diretamente.
- Tarefas Celery e consumidores precisam ser **idempotentes** (a entrega é at-least-once).
- Erros de negócio: subclasses de `ErroDominio` (o `codigo` vira o contrato da API).
- `mypy --strict` precisa passar; evite `type: ignore` sem comentário explicando o motivo.

## Invariantes que os testes protegem
- No máximo uma proposta `ACEITA` por oferta (lock + índice único parcial).
- Transições de status só pelas regras de `dominio.TRANSICOES_OFERTA`.
- Toda parada de coleta aparece exatamente uma vez nas rotas e nenhuma rota excede a capacidade.
- Cobertura mínima de 85% (CI falha abaixo disso).

# 0002 · Eventos de domínio com transactional outbox

**Status:** aceita

## Contexto
Quando uma proposta é aceita, precisamos (1) gravar no banco e (2) publicar `proposta.aceita`
no RabbitMQ. Fazer as duas coisas em sequência é um *dual write*:
- commit ok + publish falha → o evento se perde (ninguém é notificado);
- publish ok + commit falha (rollback) → publicamos algo que não aconteceu.

## Decisão
**Transactional outbox:** o evento é inserido na tabela `eventos_outbox` **na mesma
transação** da mudança de estado. Um relay (tarefa periódica do Celery beat) lê os
pendentes e publica:

```sql
SELECT ... FROM eventos_outbox WHERE publicado_em IS NULL
ORDER BY id LIMIT 100 FOR UPDATE SKIP LOCKED
```

- `SKIP LOCKED`: vários relays em paralelo dividem o trabalho sem duplicar nem esperar.
- Índice parcial `WHERE publicado_em IS NULL`: a busca continua rápida com milhões de
  eventos já publicados.
- Para no primeiro erro de publicação, preservando a ordem; incrementa `tentativas`.

O relay também dispara as **tarefas seguintes da jornada** (`oferta.criada` → enriquecer,
`oferta.aberta` → matching, `coleta.agendada` → emitir MTR). Assim a coreografia inteira
nasce de eventos persistidos.

## Consequências
- Garantia **at-least-once**: se o relay cair entre publicar e commitar, o evento sai de
  novo. Por isso **todos os consumidores e tarefas são idempotentes** (dedupe por `evento_id`,
  checagem de estado antes de agir).
- Latência de até ~2 s (intervalo do beat). Aceitável aqui. Se precisar de menos, dá
  para usar `LISTEN/NOTIFY` do Postgres ou CDC (Debezium).
- Pendência: um job de limpeza/arquivamento dos eventos antigos.
- Testado: `tests/integracao/test_concorrencia.py::test_relays_concorrentes_nao_publicam_duas_vezes`.

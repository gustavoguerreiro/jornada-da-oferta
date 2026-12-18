# 0007 · Enums como VARCHAR + CHECK, não ENUM nativo do Postgres

**Status:** aceita

## Contexto
Status e materiais são enums. O Postgres tem `CREATE TYPE ... AS ENUM`, mas adicionar ou
remover valores exige `ALTER TYPE` (que historicamente não roda dentro de transação), e
remover um valor é praticamente impossível sem recriar o tipo.

## Decisão
`sa.Enum(..., native_enum=False, create_constraint=True)`: a coluna é `VARCHAR(40)` com
uma constraint `CHECK (status IN (...))`. No Python continua sendo um `StrEnum`.

## Consequências
- Integridade garantida pelo banco do mesmo jeito.
- Evoluir os valores vira uma migração comum (drop/create da constraint), transacional.
- Custo de armazenamento um pouco maior que o ENUM nativo (4 bytes): irrelevante aqui.

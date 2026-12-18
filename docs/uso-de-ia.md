# Uso de IA no desenvolvimento

Este projeto foi desenvolvido com o **Claude Code** (agente de código da Anthropic) como par
de programação. O objetivo deste documento é ser transparente sobre **como** a IA foi usada,
onde ela acelerou, onde errou e quais salvaguardas evitaram que os erros chegassem ao código.

## Como o trabalho foi dividido

| Atividade | Papel da IA | Papel humano |
|---|---|---|
| Desenho da solução | Propor o domínio ("jornada da oferta"), o mapa vaga → projeto e o fatiamento em fases | Escolher escopo, prazo e prioridades (ex.: sem deploy real, foco em Terraform/K8s bem documentados) |
| Código | Gerar a primeira versão de serviços, rotas, algoritmos e infraestrutura | Revisar decisões de design (transações, idempotência, limites) |
| Testes | Escrever testes unitários, de integração, de concorrência e de propriedade | Definir o que é invariante de negócio (ex.: "uma única proposta aceita") |
| Debugging | Ler stack traces e logs, formular hipóteses e criar testes descartáveis para isolar a causa | Validar a explicação antes de aceitar a correção |
| Documentação | Rascunhar README, ADRs e guias | Ajustar a linguagem e conferir se cada afirmação tem um teste ou código por trás |

## Salvaguardas (por que confiar no resultado)

1. **Testes como contrato**: 80 testes, 97% de cobertura, com Postgres e Redis reais.
   O código gerado só era aceito com os testes verdes.
2. **Checagem estática rígida**: `mypy --strict` e `ruff` (incluindo regras de segurança)
   pegaram vários deslizes antes de qualquer execução.
3. **Execução real, não só testes**: a stack inteira foi subida com `docker compose` e
   exercitada pela demo, com APIs públicas de verdade. Dois dos bugs abaixo **só
   apareceram assim**.
4. **Regras do projeto para a IA** em [`CLAUDE.md`](../CLAUDE.md): convenções, comandos e
   invariantes que qualquer assistente (ou pessoa nova no time) deve respeitar.

## Casos reais desta base de código

**1. A integração que "funcionava" nos testes mas não no mundo real**
Com mocks, a geocodificação via BrasilAPI passava. Rodando a demo com CEPs reais, todas as
ofertas caíram na mesma coordenada. A investigação (consultas manuais a 8 CEPs) mostrou
que a BrasilAPI devolve o **centróide da cidade**. A cadeia foi invertida para o Nominatim,
com um espaçador distribuído para respeitar o limite de 1 req/s. Registrado no
[ADR 0005](adr/0005-geocodificacao.md).
*Lição: mocks validam o seu código, não a premissa sobre o parceiro.*

**2. O evento que sumia sem deixar log**
O relay do outbox publicava 0 eventos, sem erro aparente. Um teste descartável que
embrulhava o publicador revelou um `TypeError` do kombu (ao informar `content_type`, ele
espera o corpo já serializado). Mas por que o `logger.exception` não apareceu? Porque o
`fileConfig()` do Alembic, executado nas fixtures, **desabilita os loggers já existentes**.
Duas correções: remover o `content_type` e usar `fileConfig(..., disable_existing_loggers=False)`.

**3. O container com código velho**
A demo mostrava um comportamento que o código já não tinha. A imagem Docker estava sendo
construída com um *wheel* do próprio projeto vindo do **cache do uv** (mesma versão 0.1.0).
Correção: `uv sync --reinstall-package jornada-da-oferta` no Dockerfile.

**4. Cobertura subnotificada**
O relatório mostrava 48% em `servicos/coletas.py`, apesar de o teste da jornada passar por
ele inteiro. O SQLAlchemy assíncrono executa partes do ORM em *greenlets*, que o coverage
não rastreia por padrão. Com `concurrency = ["greenlet", "thread"]`, o número real (96%) apareceu.

**5. A migração que não subiria**
A migração gerada pelo `alembic --autogenerate` criava a FK circular `ofertas ↔ propostas`
dentro do `CREATE TABLE ofertas`, antes de `propostas` existir. A correção foi criar a FK
depois das duas tabelas e testar `upgrade → downgrade → upgrade` + `alembic check`.

**6. Um teste que provou a tese**
O aceite concorrente foi testado com uma corrida real (5 conexões, `asyncio.gather`), não
com mock. Isso garante que o `FOR UPDATE` e o índice único parcial realmente seguram a
invariante. Ver [ADR 0003](adr/0003-concorrencia-no-aceite.md).

## Onde a IA mais ajudou

- **Velocidade no "boilerplate com critério"**: configuração de ruff/mypy/pytest,
  Dockerfile multi-stage, pipelines, Terraform com comentários didáticos.
- **Testes de borda** que costumam ficar para depois: cache negativo, idempotência com corpo
  divergente, circuit breaker meio-aberto, DLQ na reentrega.
- **Debugging guiado por hipótese**: em vez de "tentar coisas", isolar com um teste
  mínimo e confirmar a causa antes de corrigir.

## Onde ela precisa de supervisão

- Pode assumir premissas plausíveis sobre APIs externas (caso 1) ou sobre comportamento de
  bibliotecas (caso 2). Execução real e testes de integração são o antídoto.
- Tende a gerar mais do que o necessário. Escopo e prioridades são decisão humana (ver
  "Limitações conhecidas" no README).

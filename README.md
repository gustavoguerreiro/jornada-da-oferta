# Jornada da Oferta ♻️

[![CI](https://github.com/gustavoguerreiro/jornada-da-oferta/actions/workflows/ci.yml/badge.svg)](https://github.com/gustavoguerreiro/jornada-da-oferta/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Cobertura](https://img.shields.io/badge/cobertura-97%25-brightgreen)
![mypy](https://img.shields.io/badge/mypy-strict-blue)

Backend de um **marketplace de resíduos recicláveis**. Uma empresa geradora (supermercado,
indústria, gráfica) publica um lote de resíduo, recicladores fazem propostas, e o sistema
conduz toda a **jornada da oferta**: do cadastro até a coleta concluída com o Manifesto de
Transporte de Resíduos (MTR) emitido.

> Projeto construído para demonstrar, num domínio real de gestão de resíduos, o que a vaga
> pede: Python/FastAPI, PostgreSQL com transações e concorrência, RabbitMQ + Celery, Redis,
> integrações externas resilientes, algoritmos, testes (pytest + coverage), Docker,
> CI/CD, AWS (Terraform) e Kubernetes.

---

## A jornada

```mermaid
sequenceDiagram
    autonumber
    actor G as Gerador
    participant API as API (FastAPI)
    participant DB as PostgreSQL
    participant W as Worker (Celery)
    participant X as APIs externas
    participant MQ as RabbitMQ
    participant N as Notificações
    actor C as Comprador

    G->>API: POST /ofertas (Idempotency-Key)
    API->>DB: oferta PENDENTE + evento no outbox (mesma transação)
    API-->>G: 202 Accepted
    W->>DB: relay do outbox (FOR UPDATE SKIP LOCKED)
    W->>MQ: publica oferta.criada
    W->>X: ViaCEP, Nominatim, cotação (cache Redis, retry, circuit breaker)
    W->>DB: oferta ABERTA
    W->>W: matching (top-K compradores, heap O(n log k))
    MQ-->>N: matching.concluido
    N-->>C: "nova oferta compatível"
    C->>API: POST /ofertas/{id}/propostas (rate limit Redis)
    G->>API: POST .../propostas/{id}/aceitar
    API->>DB: SELECT ... FOR UPDATE: aceita 1, recusa as demais (atômico)
    C->>API: POST /coletas/planejar
    API->>API: rotas: Clarke-Wright + 2-opt (caminhões com capacidade)
    W->>X: emite MTR (idempotente, retry com backoff)
    C->>API: POST /coletas/{id}/concluir
```

Máquina de estados da oferta:

```mermaid
stateDiagram-v2
    [*] --> PENDENTE_ENRIQUECIMENTO
    PENDENTE_ENRIQUECIMENTO --> ABERTA: endereço/coordenadas/cotação
    PENDENTE_ENRIQUECIMENTO --> REJEITADA: CEP inexistente
    ABERTA --> ACEITA: proposta aceita
    ACEITA --> COLETA_AGENDADA: rota planejada
    COLETA_AGENDADA --> CONCLUIDA: coleta com MTR
    PENDENTE_ENRIQUECIMENTO --> CANCELADA
    ABERTA --> CANCELADA
    ACEITA --> CANCELADA
```

## Arquitetura

```mermaid
flowchart LR
    cliente([Clientes]) -->|HTTP| api[API<br/>FastAPI]
    api --> pg[(PostgreSQL)]
    api --> redis[(Redis<br/>cache · idempotência · rate limit)]
    beat[Celery beat] -->|agenda relay| mq
    worker[Workers Celery<br/>filas: ofertas · integracoes · outbox] --> pg
    worker --> redis
    worker -->|retry · circuit breaker| ext[ViaCEP · Nominatim · BrasilAPI<br/>Cotação · MTR]
    worker -->|eventos de domínio<br/>exchange topic| mq{{RabbitMQ}}
    mq -->|tarefas| worker
    mq -->|oferta.* proposta.* coleta.*| notif[Serviço de<br/>notificações]
    notif --> pg
    mq -.->|falha definitiva| dlq[(DLQ)]
```

| Processo | O que faz |
|---|---|
| `api` | FastAPI: cadastros, ofertas, propostas, aceite, coletas, health checks |
| `worker` | Celery: enriquecimento, matching, emissão de MTR, relay do outbox |
| `beat` | Agenda o relay do outbox (uma réplica, sempre) |
| `notificacoes` | Microsserviço que consome os eventos de domínio do RabbitMQ |
| `simulador` | Imita os parceiros (cotação, MTR) com **latência e 30% de falhas**, para exercitar a resiliência |

Detalhes e decisões: [docs/arquitetura.md](docs/arquitetura.md) e [docs/adr/](docs/adr/).

## Como rodar

Pré-requisitos: Docker, [uv](https://docs.astral.sh/uv/) e `make`.

```bash
make up-dev
```

Um comando só: constrói a imagem, sobe tudo (api, worker, beat, notificações, simulador,
Postgres, Redis e RabbitMQ), **espera todos os serviços ficarem saudáveis**, roda a
demonstração da jornada completa e abre o Swagger no navegador. Se alguma porta
(8000, 5432...) já estiver ocupada, ele **escolhe a próxima livre** sozinho e mostra os
endereços no final.

| Comando | O que faz |
|---|---|
| `make up-dev` | Sobe tudo, roda a demo e abre o Swagger |
| `make up-dev-sem-demo` | Só sobe o ambiente |
| `make demo` | Roda a demonstração de novo |
| `make logs` | Acompanha api, worker e notificações (os retries aparecem aqui) |
| `make down-dev` / `make limpar` | Derruba (mantendo / apagando os dados) |

Sem `make`: `uv run python scripts/subir_dev.py` faz o mesmo. Ou, na mão,
`docker compose up -d --build` e depois `uv run python scripts/demo.py`.

- API e documentação interativa: http://localhost:8000/docs (ou a porta mostrada pelo `make up-dev`)
- Painel do RabbitMQ: http://localhost:15672 (jornada / jornada)

A demo usa **APIs reais** (ViaCEP, Nominatim) e mostra, entre outras coisas: o reenvio
idempotente, um CEP inválido sendo rejeitado, o ranking de compradores por distância,
**dois aceites simultâneos (um recebe 200 e o outro 409)**, as rotas dos caminhões, o
MTR emitido apesar das falhas do parceiro e as notificações geradas pelos eventos.

### Testes e qualidade

```bash
uv sync
uv run pytest --cov          # sobe Postgres e Redis descartáveis (testcontainers)
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

- **80 testes**, **97% de cobertura** (o CI falha abaixo de 85%).
- Os testes de integração usam **Postgres e Redis reais**, e o esquema é criado pelas
  **migrações do Alembic** (as migrações também são testadas).
- Concorrência testada de verdade: 5 aceites simultâneos em 5 conexões, só 1 vence; dois
  relays do outbox em paralelo não publicam o mesmo evento.
- Algoritmos testados por propriedades (toda parada visitada uma vez, capacidade
  respeitada) e comparados com **força bruta** em instâncias pequenas (no máximo 10% acima do ótimo).
- `mypy --strict`, `ruff` com regras de segurança (bandit), complexidade e async.
- `pre-commit install` roda os mesmos checks antes de cada commit.

## Endpoints

| Método | Rota | Descrição |
|---|---|---|
| POST | `/geradores` · `/compradores` | Cadastros |
| POST | `/ofertas` | Publica oferta (**202**, assíncrono, aceita `Idempotency-Key`) |
| GET | `/ofertas` | Lista com filtros (`status`, `material`, `gerador_id`) e paginação |
| GET | `/ofertas/{id}` · `/ofertas/{id}/sugestoes` | Detalhe e ranking do matching |
| POST | `/ofertas/{id}/cancelar` | Cancela (máquina de estados valida) |
| POST | `/ofertas/{id}/propostas` | Proposta (**rate limit** por comprador) |
| POST | `/ofertas/{id}/propostas/{pid}/aceitar` | Aceite transacional (`Idempotency-Key`) |
| POST | `/coletas/planejar` | Roteiriza as ofertas aceitas em caminhões |
| GET/POST | `/coletas/{id}` · `/coletas/{id}/concluir` | Consulta e conclusão (exige MTR) |
| GET | `/notificacoes/{destinatario_id}` | Notificações geradas pelo consumidor |
| GET | `/saude/vivo` · `/saude/pronto` | Liveness e readiness (Postgres + Redis) |

Erros de negócio têm formato estável: `{"codigo": "transicao_invalida", "mensagem": "..."}`.

## Destaques técnicos

**Transações e concorrência (PostgreSQL)**
- Aceite com `SELECT ... FOR UPDATE`: o segundo clique espera o primeiro e recebe 409.
- **Índice único parcial** (`WHERE status = 'ACEITA'`): o banco garante no máximo uma
  proposta aceita por oferta, mesmo diante de um bug na aplicação (defesa em profundidade).
- `FOR SHARE` ao criar proposta: várias propostas simultâneas são permitidas, mas não
  durante um aceite ou cancelamento.
- Chamadas HTTP externas **fora** das transações: nada de lock segurado esperando terceiros.
- Optimistic locking (`version_id_col`), constraints `CHECK` e constraints com nome padronizado.

**Mensageria (RabbitMQ + Celery)**
- **Transactional outbox**: o evento é gravado no mesmo commit da mudança de estado. O relay
  publica com `FOR UPDATE SKIP LOCKED` (vários relays em paralelo sem duplicar).
- Exchange `topic`, bindings por padrão (`proposta.*`), **DLQ** via dead-letter exchange.
- Celery com `acks_late`, `prefetch=1`, filas separadas (integrações lentas não atrasam o
  matching) e retry com backoff exponencial + jitter.
- Entrega *at-least-once* + **consumidores idempotentes** (`UNIQUE` + `ON CONFLICT DO NOTHING`).

**Redis**
- Cache-aside com **cache negativo** (CEP inexistente não martela a API).
- **Idempotency-Key** com `SET NX`, replay da resposta e detecção de corpo divergente.
- **Rate limit por janela deslizante** (sorted set + `MULTI/EXEC`).
- **Espaçador distribuído**: respeita 1 req/s do Nominatim mesmo com N workers.

**Integrações**: timeout explícito, retry só para erros transitórios (5xx, 429, rede),
**circuit breaker**, cadeia de provedores com fallback, degradação graciosa (cotação fora
do ar não impede a oferta de abrir) e Idempotency-Key na emissão do MTR.

**Algoritmos** ([docs/algoritmos.md](docs/algoritmos.md)): ranking multicritério com
heap (O(n log k)), pré-filtro geográfico por *bounding box* no SQL + haversine em memória,
e roteirização de veículos com capacidade (**Clarke-Wright** O(n² log n) + **2-opt**).

## Infraestrutura

- **Docker**: imagem multi-stage, usuário não root, healthcheck, uma imagem para todos os processos.
- **CI/CD**: [GitHub Actions](.github/workflows/ci.yml) e [Bitbucket Pipelines](bitbucket-pipelines.yml)
  (lint → testes com Postgres/Redis → build → validação de Terraform/K8s → deploy manual via OIDC).
- **AWS com Terraform** ([infra/terraform](infra/terraform), explicado em
  [docs/terraform-explicado.md](docs/terraform-explicado.md)): VPC, ECS Fargate, RDS,
  ElastiCache, Amazon MQ, ALB, Secrets Manager e autoscaling (worker escala pelo **tamanho da fila**).
- **Kubernetes** ([infra/k8s](infra/k8s), explicado em
  [docs/kubernetes-explicado.md](docs/kubernetes-explicado.md)): Kustomize com overlays
  local e produção, probes, HPA, PDB, NetworkPolicy, KEDA e External Secrets.

## Mapa vaga → projeto

| Requisito da vaga | Onde está |
|---|---|
| Python 3 + FastAPI | `src/jornada/api`, Python 3.12, tipagem estrita |
| Transactions em PostgreSQL | `servicos/propostas.py` (aceite), `eventos.py` (outbox), [ADR 0003](docs/adr/0003-concorrencia-no-aceite.md) |
| RabbitMQ entre microsserviços | `worker/publicador.py` → `notificacoes/consumidor.py` (topic + DLQ) |
| Celery consumindo do broker | `worker/` (filas, retries, beat) |
| Redis (cache e dados) | `cache.py` (cache, idempotência, rate limit, espaçador) e backend do Celery |
| APIs externas e integrações | `integracoes/` (ViaCEP, Nominatim, BrasilAPI, cotação, MTR) |
| Algoritmos e otimização | `algoritmos/` + [docs/algoritmos.md](docs/algoritmos.md) |
| pytest + coverage | `tests/` (80 testes, 97%), gate de 85% no CI |
| Linters | ruff + mypy strict + pre-commit |
| Docker | `Dockerfile`, `docker-compose.yml` |
| AWS | `infra/terraform` |
| CI/CD (Bitbucket ou similar) | `bitbucket-pipelines.yml`, `.github/workflows/` |
| Diferencial: Kubernetes | `infra/k8s` |
| Diferencial: documentação | `docs/` (arquitetura, ADRs, guias) |
| Diferencial: arquitetura | outbox, idempotência, ADRs, separação domínio/serviço/infra |
| Diferencial: IA no desenvolvimento | [docs/uso-de-ia.md](docs/uso-de-ia.md), [CLAUDE.md](CLAUDE.md) |

## Estrutura

```
src/jornada/
  dominio.py          regras puras: enums, máquina de estados, erros de negócio
  algoritmos/         geo, matching (top-K), rotas (CVRP): sem I/O, 100% testáveis
  servicos/           casos de uso; cada função controla a própria transação
  integracoes/        clientes HTTP resilientes e provedores externos
  api/                FastAPI (rotas finas, sem regra de negócio)
  worker/             Celery: tarefas, publicador RabbitMQ, configuração das filas
  notificacoes/       microsserviço consumidor
  simulador/          parceiros fake (cotação, MTR) com falhas
  cache.py eventos.py modelos.py esquemas.py recursos.py config.py
migrations/           Alembic
tests/unit            algoritmos, domínio, cliente HTTP, simulador
tests/integracao      API, jornada completa, concorrência, Redis, mensageria
infra/terraform       AWS
infra/k8s             Kubernetes (kustomize)
docs/                 arquitetura, ADRs, guias
```

## Limitações conhecidas e próximos passos

Escolhas de escopo conscientes, documentadas para discussão:

- **Autenticação/autorização** (OAuth2/JWT por perfil gerador/comprador) ficou fora.
- **Distância em linha reta** (haversine). O próximo passo é a matriz de distâncias de um
  motor de rotas (OSRM) e janelas de horário de coleta (VRPTW).
- **Observabilidade**: logs JSON com request id já existem. Faltam tracing (OpenTelemetry)
  e métricas de negócio (Prometheus).
- **Limpeza do outbox**: um job para arquivar os eventos publicados antigos (ou particionamento).
- **Notificações** gravam no mesmo Postgres por simplicidade. Num cenário real, banco
  próprio e envio de verdade (e-mail/webhook). Ver [ADR 0001](docs/adr/0001-monolito-modular-e-servico-de-notificacoes.md).

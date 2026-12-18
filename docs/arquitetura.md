# Arquitetura

## Visão em camadas

```
          ┌──────────────────────────────────────────────┐
 entrada  │  api/ (FastAPI)      worker/ (Celery)         │  adaptadores: HTTP, filas
          │  notificacoes/ (consumidor kombu)             │
          ├──────────────────────────────────────────────┤
 casos de │  servicos/  ofertas · propostas · coletas ·   │  orquestram transações,
 uso      │             cadastros · notificacoes          │  chamam domínio e integrações
          ├──────────────────────────────────────────────┤
 domínio  │  dominio.py (estados, regras, erros)          │  Python puro, sem I/O
          │  algoritmos/ (geo, matching, rotas)           │
          ├──────────────────────────────────────────────┤
 infra    │  modelos.py (ORM) · eventos.py (outbox) ·     │  banco, Redis, HTTP, broker
          │  cache.py (Redis) · integracoes/ · db.py      │
          └──────────────────────────────────────────────┘
```

Regras que mantêm a separação:
- **Rotas HTTP são finas**: validam a entrada (Pydantic), chamam um serviço e serializam
  a saída. Nenhuma regra de negócio na camada HTTP.
- **Cada função de serviço controla a própria transação** (`async with sessao.begin()`).
  Fica explícito no código onde começa e termina cada unidade atômica.
- **Domínio e algoritmos não fazem I/O**: são testados com dados em memória, rápido e sem mocks.
- **Composition root** em `recursos.py`: API, worker e testes montam as dependências no
  mesmo lugar, e os testes trocam só o que precisam (ex.: URLs das APIs externas).

## Fluxo de dados e consistência

| Etapa | Onde roda | Transação | Garantia |
|---|---|---|---|
| Criar oferta | API | 1 transação: oferta + evento outbox | atômica; `Idempotency-Key` opcional |
| Enriquecer | worker (fila `integracoes`) | leitura → HTTP fora da transação → transação curta com `FOR UPDATE` | idempotente (só age se `PENDENTE`) |
| Matching | worker (fila `ofertas`) | 1 transação: apaga/insere sugestões + evento | idempotente (recalcula) |
| Proposta | API | `FOR SHARE` na oferta + insert + evento | UNIQUE (oferta, comprador) |
| Aceite | API | `FOR UPDATE` na oferta e na proposta + update em lote + evento | 1 aceita por oferta (lock + índice parcial) |
| Planejar coletas | API | `FOR UPDATE OF ofertas` + inserts + eventos | planejamentos concorrentes serializados |
| Emitir MTR | worker (fila `integracoes`) | HTTP fora da transação; grava com `FOR UPDATE` | Idempotency-Key no parceiro + checagem de estado |
| Notificar | serviço de notificações | insert `ON CONFLICT DO NOTHING` | efeito único por (evento, destinatário) |

## Mensageria

**Exchange de eventos** `jornada.eventos` (topic, durável). Routing key = tipo do evento:

| Evento | Emitido quando | Consumidores |
|---|---|---|
| `oferta.criada` | oferta publicada | relay → tarefa `enriquecer_oferta` |
| `oferta.aberta` / `oferta.rejeitada` | enriquecimento concluído | relay → `calcular_matching`; notificações |
| `matching.concluido` | ranking calculado | notificações (avisa os compradores sugeridos) |
| `proposta.recebida` / `proposta.aceita` | propostas | notificações |
| `coleta.agendada` | rota planejada | relay → `emitir_mtr`; notificações |
| `coleta.mtr_emitido` / `coleta.concluida` | MTR e conclusão | notificações |
| `oferta.cancelada` | cancelamento | (nenhum hoje; o ponto de extensão fica pronto) |

**Filas do Celery** (exchange direct `celery`):
- `integracoes`: tarefas que chamam terceiros (lentas, com retry e backoff de até 5 min).
- `ofertas`: matching (CPU, rápido).
- `outbox`: relay de eventos. Fica isolado para nunca esperar atrás de uma integração lenta.

**Fila do serviço de notificações**: `notificacoes.eventos`, com bindings `oferta.*`,
`proposta.*`, `matching.*`, `coleta.*` e `x-dead-letter-exchange` apontando para
`jornada.eventos.dlx` → `notificacoes.dlq`. Uma mensagem que falha volta para a fila uma
vez; se falhar de novo, vai para a DLQ e não trava as demais.

## Resiliência das integrações

```
chamada ──► circuit breaker aberto? ──sim──► falha imediata (CircuitoAberto)
                  │ não
                  ▼
            requisição com timeout
                  │
     rede/5xx/429 ├──► retry com backoff exponencial + jitter (tenacity, até N vezes)
                  │         └─ esgotou ──► ErroIntegracao (transitório) ──► Celery reagenda
     4xx          ├──► ErroIntegracaoPermanente (não adianta repetir)
     2xx          └──► sucesso (zera o contador do breaker)
```

Dois níveis de retry de propósito: o **tenacity** absorve soluços de milissegundos dentro
da tarefa; o **Celery** reagenda a tarefa inteira (backoff de até 5 min) quando o parceiro
está fora por mais tempo, sem prender um worker esperando.

## Segurança (resumo)
- Segredos só por variável de ambiente (Secrets Manager / Secret do K8s). Nada no repositório.
- Containers sem root, `readOnlyRootFilesystem`, capabilities removidas (K8s).
- Rede: banco, Redis e broker só em sub-redes privadas, acessíveis apenas pelo SG da aplicação.
- `ruff` com regras do bandit (`S`) no CI; ECR com varredura de CVE no push.
- Pendente (fora do escopo): autenticação e autorização por perfil.

# 0003 · Concorrência no aceite: lock pessimista + índice único parcial + idempotência

**Status:** aceita

## Contexto
O gerador pode clicar duas vezes em "aceitar", ou aceitar propostas diferentes em duas
abas, ou o app pode refazer a requisição após um timeout. A invariante de negócio é
**no máximo uma proposta aceita por oferta**, e a oferta não pode ser vendida duas vezes.

## Decisão
Três camadas, cada uma cobrindo uma falha diferente:

1. **Lock pessimista** (`SELECT ... FOR UPDATE` na oferta) dentro da transação do aceite.
   O segundo aceite **espera** o primeiro terminar, relê a oferta já `ACEITA` e recebe
   `409 transicao_invalida`. As demais propostas pendentes são recusadas no mesmo `UPDATE`
   (com `RETURNING` para saber quem notificar).
2. **Índice único parcial** `UNIQUE (oferta_id) WHERE status = 'ACEITA'`: mesmo que um bug
   futuro pule a regra, o **banco** recusa a segunda aceita.
3. **Idempotency-Key** (Redis): o *mesmo* pedido repetido (retry de rede) devolve a mesma
   resposta, com o header `Idempotent-Replayed: true`, em vez de um 409 confuso.

## Por que pessimista e não otimista aqui?
Optimistic locking (coluna `versao`, também presente) é ótimo quando o conflito é raro e
dá para pedir ao usuário que "tente de novo". No aceite o conflito é exatamente o cenário
que queremos tratar, a seção crítica é curta (milissegundos, sem I/O externo dentro) e a
resposta correta para o perdedor é "já foi aceita", não "tente de novo". O lock de linha
só bloqueia aquela oferta, então não há contenção global.

## Consequências
- Testado com corrida real: 5 aceites simultâneos em 5 conexões → 1 sucesso, 4 conflitos,
  1 único evento no outbox (`test_aceites_simultaneos_so_um_vence`).
- Criação de proposta usa `FOR SHARE`: várias propostas simultâneas convivem, mas não
  entram durante um aceite/cancelamento.

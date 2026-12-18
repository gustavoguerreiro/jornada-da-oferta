# 0005 · Geocodificação: Nominatim primeiro, BrasilAPI como fallback

**Status:** aceita (revisada durante o desenvolvimento)

## Contexto
Matching por distância e roteirização dependem de coordenadas boas. A primeira versão
usava a BrasilAPI (CEP v2) como provedor principal.

## O que descobrimos
Rodando a demo com CEPs reais, **todas as ofertas de São Paulo caíram no mesmo ponto**
(-23.5475, -46.6361) e as duas rotas tinham a mesma distância. Investigando:

| CEP | Logradouro | Coordenada da BrasilAPI |
|---|---|---|
| 01310-100 | Av. Paulista | -23.5475, -46.6361 |
| 04538-133 | Av. Brig. Faria Lima | -23.5475, -46.6361 |
| 05508-000 | Av. Prof. Lineu Prestes | -23.5475, -46.6361 |

A BrasilAPI devolve o **centróide da cidade** para esses CEPs. O Nominatim
(OpenStreetMap), consultado pelo endereço do ViaCEP, devolve a posição da rua.

## Decisão
- Cadeia de provedores: **Nominatim → BrasilAPI**. Um erro permanente de um provedor
  passa para o próximo.
- Política de uso do Nominatim (máx. 1 req/s, User-Agent identificável): **espaçador
  distribuído no Redis** (`SET NX PX 1100`), que vale para todos os workers juntos, e
  **cache de 7 dias** por CEP.
- O cliente pode mandar latitude/longitude na criação da oferta (ex.: o app já tem o GPS),
  e aí nenhuma chamada externa é feita.

## Consequências
- Rotas e distâncias passaram a fazer sentido na demo (zona oeste num caminhão, centro no outro).
- Em produção, com volume alto, o Nominatim público não serve: seria preciso um provedor
  pago (Google, HERE) ou um Nominatim próprio. A cadeia de provedores torna essa troca local.
- Lição registrada: validar integrações com dados reais cedo, não só com mocks.

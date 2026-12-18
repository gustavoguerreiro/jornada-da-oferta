# 0006 · Roteirização com heurísticas (Clarke-Wright + 2-opt)

**Status:** aceita

## Contexto
O comprador precisa buscar vários lotes aceitos com caminhões de capacidade limitada. Isso
é o **CVRP** (Capacitated Vehicle Routing Problem), que é NP-difícil: a solução exata cresce
exponencialmente (10 paradas já dão 3,6 milhões de ordens possíveis só para um caminhão).

## Decisão
1. **Clarke-Wright (savings)**, O(n² log n): parte de uma rota por parada e junta as
   rotas na ordem da maior economia `s(i,j) = d(0,i) + d(0,j) - d(i,j)`, respeitando a capacidade.
2. **2-opt**, O(n²) por passada: em cada rota, inverte trechos enquanto isso encurtar o
   percurso (remove cruzamentos).

## Alternativas
- *Exato* (programação inteira, OR-Tools com solver exato): inviável acima de ~15 paradas
  dentro de uma requisição HTTP.
- *OR-Tools com metaheurísticas*: excelente, mas é uma dependência pesada. É o próximo
  passo natural se surgirem janelas de horário (VRPTW) e frota heterogênea.

## Consequências
- Qualidade verificada contra força bruta: em instâncias de 7 paradas, a solução fica no
  máximo 10% acima do ótimo (`test_qualidade_proxima_do_otimo_em_instancias_pequenas`).
- Testes de propriedade garantem: toda parada visitada exatamente uma vez e nenhuma rota
  acima da capacidade.
- Distâncias em linha reta (haversine). Com um motor de rotas (OSRM), basta trocar a
  matriz de distâncias, porque o algoritmo não muda.

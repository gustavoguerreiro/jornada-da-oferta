# Algoritmos

Todos ficam em `src/jornada/algoritmos/`, sem I/O, com testes unitários e de propriedade.

## 1. Distância e pré-filtro geográfico (`geo.py`)

- **Haversine**, O(1): distância de grande círculo entre dois pontos (lat/lon).
- **Bounding box**: o retângulo que contém o círculo de raio *r*. Ele vira um filtro
  `latitude BETWEEN ... AND longitude BETWEEN ...` no SQL, usando o índice
  `(latitude, longitude)`, e só os candidatos dentro da caixa passam pelo cálculo exato
  em memória. É o padrão "filtro barato e grosso no banco, filtro caro e exato na aplicação".
  (Com PostGIS seria um índice GiST + `ST_DWithin`. Aqui o objetivo foi mostrar o raciocínio
  sem a extensão.)

## 2. Matching oferta → compradores (`matching.py`)

**Entrada:** o lote (material, kg, local) e N compradores candidatos.

1. **Filtros eliminatórios**, O(1) cada: aceita o material? Tem capacidade livre no mês?
   A oferta está dentro do raio de atuação dele?
2. **Pontuação** em [0, 1]:
   `0,5 × proximidade + 0,3 × reputação + 0,2 × folga de capacidade`
   - proximidade = `1 − distância / raio` (sem coordenadas: neutro, 0,5)
   - reputação = `avaliação / 5`
   - folga = `min(1, capacidade_livre / (2 × quantidade))`
3. **Top-K com heap** (`heapq.nlargest`): **O(n log k)** em tempo e O(k) em memória,
   contra O(n log n) de ordenar tudo. Com k = 5 e n = 100 mil, a diferença é de ~17 para
   ~2,3 comparações por candidato.
4. **Desempate determinístico** (maior pontuação → menor distância → menor id): mesmo
   input, mesmo output, o que torna o resultado testável e auditável.

Testes: filtros parametrizados, valor exato da pontuação máxima, top-K igual à ordenação
completa em 300 candidatos aleatórios, desempate por id.

## 3. Roteirização das coletas (`rotas.py`)

Problema: **CVRP** (roteamento de veículos com capacidade), NP-difícil. Ver
[ADR 0006](adr/0006-roteirizacao-heuristica.md).

### Clarke-Wright (savings), O(n² log n)
```
para cada parada i: rota_i = [depósito, i, depósito]
para cada par (i, j): economia(i, j) = d(0,i) + d(0,j) − d(i,j)
ordene os pares por economia decrescente
para cada par (i, j):
    se i e j estão em rotas diferentes,
       ambos nas pontas das suas rotas,
       e a soma das cargas cabe no caminhão:
         una as rotas por i–j
```
Intuição: a economia é quanto se deixa de rodar ao atender i e j na mesma viagem, em vez
de voltar ao depósito entre eles.

### 2-opt, O(n²) por passada
Para cada par de arestas (a→b, c→e), testa trocar por (a→c, b→e), o que inverte o trecho
b…c. Aplica enquanto houver melhora. Remove os "cruzamentos", que nunca são ótimos no
plano euclidiano.

### Garantias testadas
- Toda parada aparece **exatamente uma vez** (20 instâncias aleatórias, até 25 paradas).
- Nenhuma rota acima da capacidade.
- Comparação com **força bruta** (7! = 5.040 permutações): no máximo 10% acima do ótimo.
- Lote maior que o caminhão gera um erro de negócio explícito (`CargaExcedeCapacidade`).

## Complexidade resumida

| Operação | Tempo | Espaço |
|---|---|---|
| Haversine | O(1) | O(1) |
| Matching | O(n log k) | O(k) |
| Matriz de distâncias | O(n²) | O(n²) |
| Clarke-Wright | O(n² log n) | O(n²) |
| 2-opt (por passada) | O(m²) por rota | O(m) |

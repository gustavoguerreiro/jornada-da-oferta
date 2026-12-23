# Kubernetes explicado (infra/k8s)

Guia para entender, rodar e **defender numa entrevista** os manifests do projeto.

## 1. Conceitos usados, com o paralelo no ECS

| Objeto K8s | Para que serve | Equivalente no ECS (Terraform) | Arquivo |
|---|---|---|---|
| **Pod** | 1+ containers rodando juntos; a menor unidade | Task | (criado pelos Deployments) |
| **Deployment** | Mantém N réplicas de um Pod e faz rolling update | Service | `api.yaml`, `worker.yaml`... |
| **Service** | DNS/IP estável que balanceia entre os Pods | Target group / Service Connect | `api.yaml` |
| **Ingress** | Entrada HTTP externa (vira um ALB na AWS) | ALB + listener | `overlays/producao/ingress.yaml` |
| **ConfigMap** | Configuração não sensível | `environment` da task | `configmap.yaml` |
| **Secret** | Configuração sensível | `secrets` + Secrets Manager | gerado pelos overlays |
| **Job** | Roda até terminar (não reinicia para sempre) | `run-task` avulsa | `migracao.yaml` |
| **StatefulSet** | Pods com identidade e disco estáveis (bancos) | (RDS gerenciado) | `overlays/local/infra.yaml` |
| **HPA** | Autoscaling por métrica (CPU) | App Auto Scaling | `api.yaml` |
| **PodDisruptionBudget** | Mínimo de Pods de pé em manutenções | `minimum_healthy_percent` | `api.yaml` |
| **NetworkPolicy** | Firewall entre Pods | Security groups | `network-policy.yaml` |
| **Probes** | liveness (reinicia), readiness (tira do balanceamento), startup | health check do ALB | `api.yaml` |

## 2. Kustomize: base + overlays

```
infra/k8s/
  base/                 o que é igual em qualquer cluster (app)
  overlays/local/       + Postgres/Redis/RabbitMQ/simulador no cluster, 1 réplica, imagem local
  overlays/producao/    + imagem do ECR, Ingress ALB, segredos do AWS Secrets Manager, KEDA
```

O Kustomize não usa templates (diferente do Helm): parte de YAML válido e aplica
**patches** por cima. `kubectl kustomize infra/k8s/overlays/producao` mostra o resultado final.

## 3. Rodando localmente com kind

```bash
kind create cluster --name jornada
docker build -t jornada-da-oferta:local .
kind load docker-image jornada-da-oferta:local --name jornada   # imagem sem registro

kubectl apply -k infra/k8s/overlays/local
kubectl -n jornada get pods -w                 # esperar tudo Running / Completed
kubectl -n jornada logs job/migracao           # migrações aplicadas?
kubectl -n jornada port-forward svc/api 8000:80
uv run python scripts/demo.py                  # a mesma demo do docker compose

# limpar
kind delete cluster --name jornada
```

Validado num cluster kind: a demo completa passa dentro do Kubernetes. Rodar de verdade
revelou dois problemas que a validação de schema do CI não pega:
- `runAsNonRoot` com `USER app` no Dockerfile: o Kubernetes só verifica UID **numérico**, e o
  pod ficava em `CreateContainerConfigError`. Agora a imagem usa `USER 10001`.
- A readiness do RabbitMQ local rodava um comando antes do servidor e causava reinícios.
  Agora é uma checagem de porta (`tcpSocket`).

O kind não traz o metrics-server, então o HPA mostra `<unknown>` para CPU localmente.

Comandos úteis para investigar:
```bash
kubectl -n jornada describe pod <pod>          # eventos: imagem não encontrada, probe falhando, OOM...
kubectl -n jornada logs deploy/worker -f
kubectl -n jornada get hpa
kubectl -n jornada rollout status deploy/api
kubectl -n jornada rollout undo deploy/api     # volta para a versão anterior
```

## 4. Decisões que valem ser explicadas

**Três probes na API, cada uma com um papel**
- `startupProbe`: dá até 60 s para a aplicação subir antes de as outras probes valerem.
- `livenessProbe` (`/saude/vivo`): "o processo travou?" Se falhar, o K8s **reinicia** o container.
- `readinessProbe` (`/saude/pronto`, que checa Postgres e Redis): "consigo atender agora?"
  Se falhar, o Pod **sai do Service** sem ser reiniciado. Isso evita o erro clássico de
  reiniciar todos os Pods em cascata quando o banco oscila.

**Rolling update sem perder capacidade**: `maxUnavailable: 0, maxSurge: 1`. Sobe um Pod
novo, espera ficar *ready*, derruba um antigo, e repete.

**Beat com `strategy: Recreate` e 1 réplica**: nunca dois agendadores (relay em dobro).

**Worker com `terminationGracePeriodSeconds: 120`**: no SIGTERM o Celery para de pegar
tarefas novas e termina a atual ("warm shutdown"). Com `acks_late`, se mesmo assim morrer,
a mensagem volta para a fila.

**KEDA no worker em vez de HPA por CPU**: escala pelo **tamanho da fila** no RabbitMQ
(50 mensagens por Pod na fila `integracoes`). O worker espera I/O, então CPU não indica
carga. O KEDA cria e gerencia um HPA por baixo.

**Segredos em produção com External Secrets Operator**: o segredo continua no AWS
Secrets Manager (criado pelo Terraform). O operador sincroniza para um Secret do K8s,
autenticando por **IRSA** (service account ↔ role IAM, sem chave estática).

**Segurança dos Pods**: `runAsNonRoot`, `readOnlyRootFilesystem` (com `/tmp` em
`emptyDir`), `allowPrivilegeEscalation: false`, `capabilities: drop [ALL]` e seccomp
`RuntimeDefault`. Passa no perfil *restricted* dos Pod Security Standards.

**NetworkPolicy "nega tudo, libera o necessário"**: só a API recebe conexões, na porta
8000. Workers e consumidores só fazem conexões de saída.

**Requests e limits**: `requests` reservam CPU/memória para o scheduler. O `limit` de
memória protege o nó (o container que passa dele sofre OOMKill). **Sem limit de CPU** de
propósito: limitar CPU causa *throttling* e latência, e o request já garante a parte de cada um.

**Migrações como Job**: roda uma vez, antes da nova versão. Em GitOps (Argo CD) vira um hook
`PreSync`; com Helm, um hook `pre-upgrade`.

## 5. Perguntas prováveis

- **"Diferença entre Deployment e StatefulSet?"** Deployment: Pods intercambiáveis, sem
  identidade (API, workers). StatefulSet: nome e disco estáveis por réplica, ordem de
  criação (bancos, brokers).
- **"Pod em CrashLoopBackOff, o que você faz?"** `kubectl describe pod` (eventos),
  `kubectl logs --previous` (log da execução que morreu). Depois checar config/segredo,
  probe agressiva demais ou OOMKilled (`describe` mostra o motivo).
- **"Como faria canary/blue-green?"** Argo Rollouts ou Flagger, ou dois Deployments
  atrás de um Ingress com pesos.
- **"Helm ou Kustomize?"** Kustomize para o próprio app (YAML puro, patches por ambiente).
  Helm para distribuir pacotes parametrizáveis ou instalar terceiros (KEDA, ESO).
- **"Por que não rodar o Postgres no cluster em produção?"** Dá (operadores como
  CloudNativePG), mas backup, failover e upgrade viram responsabilidade do time. Com RDS,
  ficam com a AWS.

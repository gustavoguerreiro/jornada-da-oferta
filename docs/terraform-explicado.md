# Terraform explicado (infra/terraform)

Guia para entender, rodar e **defender numa entrevista** a infraestrutura AWS do projeto.

## 1. Conceitos em 2 minutos

| Conceito | O que é | Neste projeto |
|---|---|---|
| **IaC** | Infraestrutura descrita em código, versionada no git e revisada em PR | Tudo em `infra/terraform/*.tf` |
| **Provider** | Plugin que sabe falar com uma API (AWS, GitHub...) | `hashicorp/aws` e `hashicorp/random` (`versions.tf`) |
| **Resource** | Algo que o Terraform cria e gerencia | `aws_db_instance.postgres`, `aws_ecs_service.app`... |
| **Data source** | Algo que só é **lido** | `data.aws_availability_zones.disponiveis` |
| **Module** | Pacote reutilizável de resources | `terraform-aws-modules/vpc/aws` em `rede.tf` |
| **Variable / Output** | Parâmetros de entrada / valores exportados | `variables.tf` / `outputs.tf` |
| **Locals** | Valores calculados reutilizados | `locals.tf` (lista dos serviços, prefixos) |
| **State** | Arquivo onde o Terraform lembra o que criou (mapeia código ↔ IDs reais na AWS) | Remoto no **S3**, com **lock no DynamoDB** |
| **Plan / Apply** | `plan` mostra o *diff* (o que vai criar/mudar/destruir); `apply` executa | Sempre revisar o plan antes |

Fluxo mental: **código desejado** + **state (o que existe)** → `plan` calcula a diferença → `apply` aplica.

## 2. O que é criado

```
                          Internet
                             │
                 ┌───────────▼───────────┐   sub-redes PÚBLICAS (2 AZs)
                 │   ALB (alb.tf)         │
                 └───────────┬───────────┘
          ┌──────────────────┼──────────────────────┐  sub-redes PRIVADAS (2 AZs)
          │   ECS Fargate (ecs.tf)                   │
          │   api ×2..6   worker ×1..8   beat ×1     │──► NAT ──► APIs externas
          │   notificacoes ×2                        │
          └───┬──────────────┬───────────────┬──────┘
              │              │               │
       RDS Postgres   ElastiCache Redis   Amazon MQ (RabbitMQ)      (dados.tf)
```

| Arquivo | Conteúdo | Por que assim |
|---|---|---|
| `versions.tf` | Versões fixadas, backend S3, tags padrão | Reprodutibilidade; custo rastreável por tag |
| `variables.tf` | Região, ambiente, tamanhos, certificado | `validation` impede ambiente com nome errado |
| `locals.tf` | Os 4 serviços (mesma imagem, comandos diferentes), env vars, segredos | Uma lista só gera task definitions e services com `for_each` |
| `rede.tf` | VPC, 2 AZs, sub-redes públicas e privadas, NAT | Banco/broker nunca ficam expostos; 1 NAT em homologação, 1 por AZ em produção |
| `seguranca.tf` | Security groups em cadeia | Internet → ALB → app → dados. Cada camada só aceita a anterior |
| `segredos.tf` | Senhas aleatórias + Secrets Manager | Senha fora do código e da task definition |
| `dados.tf` | RDS, ElastiCache, Amazon MQ | Produção: multi-AZ, backups longos, proteção contra exclusão |
| `ecr.tf` | Registro de imagens | Tags imutáveis, scan de vulnerabilidades, retenção de 30 imagens |
| `iam.tf` | Execution role e task role | Menor privilégio: só lê o segredo **desta** aplicação |
| `alb.tf` | Load balancer, target group, listeners | Health check em `/saude/pronto`; HTTPS com TLS 1.3 quando há certificado |
| `ecs.tf` | Cluster, log groups, task definitions, services | Circuit breaker com rollback; beat nunca duplicado |
| `autoscaling.tf` | API por CPU, worker por fila | Ver seção 5 |
| `outputs.tf` | URL da API, ECR, cluster | O pipeline usa esses valores |

## 3. Como rodar (passo a passo)

```bash
cd infra/terraform

# 0) Sem credenciais: só valida a sintaxe e as referências (é o que o CI faz)
terraform fmt -check -recursive
terraform init -backend=false
terraform validate

# 1) Com uma conta AWS: configurar o state remoto (uma vez)
cp backend.hcl.example backend.hcl          # bucket S3 + tabela DynamoDB
terraform init -backend-config=backend.hcl

# 2) Variáveis do ambiente
cp terraform.tfvars.example terraform.tfvars

# 3) Ver o que vai acontecer e aplicar
terraform plan -out=plano.tfplan
terraform apply plano.tfplan

# 4) Primeira imagem e deploys seguintes: pipeline (.github/workflows/deploy.yml)
#    ou manualmente:  ECS_CLUSTER=$(terraform output -raw cluster_ecs) ../../scripts/deploy_ecs.sh <imagem>
```

> Neste projeto o `apply` **não** foi executado (a vaga não exigia deploy real, e ele tem
> custo). O código é validado no CI com `terraform validate`.

## 4. Decisões que valem ser explicadas

**Por que ECS Fargate e não EKS (Kubernetes) ou EC2?**
Fargate não tem servidor para corrigir nem escalar, e o custo de entrada é baixo. EKS faz
sentido quando já existe plataforma de K8s na empresa ou muitos serviços. Por isso o
projeto também tem manifests K8s (`infra/k8s`): a aplicação roda nos dois.

**Por que serviços gerenciados (RDS, ElastiCache, Amazon MQ)?**
Backup, failover, patches e monitoramento ficam com a AWS. Rodar Postgres/RabbitMQ em
container de produção é possível, mas o custo operacional raramente compensa.

**Como a senha chega à aplicação sem aparecer em lugar nenhum?**
`random_password` gera a senha → ela vai para o **Secrets Manager** → a task definition
referencia o segredo (`valueFrom = arn:...:JORNADA_DATABASE_URL::`) → o agente do ECS
injeta como variável de ambiente ao iniciar o container, usando a **execution role**, que
só pode ler esse segredo. Ponto de atenção: o valor fica no **state**, por isso o state
fica num S3 criptografado e com acesso restrito.

**O que é o `lifecycle { ignore_changes = [task_definition, desired_count] }`?**
Depois de criado o serviço, quem troca a imagem é o pipeline de deploy e quem muda a
quantidade de tarefas é o autoscaling. Sem isso, o próximo `terraform apply` "desfaria"
o deploy e o autoscaling. É a fronteira entre *infra* (Terraform) e *release* (pipeline).

**Por que o beat tem `maximum_percent = 100` e `minimum_healthy_percent = 0`?**
No rolling update padrão o ECS sobe a tarefa nova antes de derrubar a antiga. Com o beat,
isso significaria dois agendadores por alguns segundos, ou seja, relay agendado em dobro.
Com 100/0, ele derruba a antiga primeiro.

**`deployment_circuit_breaker` com `rollback = true`?**
Se as tarefas novas não ficarem saudáveis (crash, health check falhando), o ECS para o
deploy e volta sozinho para a versão anterior.

## 5. Autoscaling

- **API**: *target tracking* de CPU em 60%. Sobe rápido (cooldown de 60 s) e desce devagar (300 s).
- **Worker**: target tracking na métrica `MessageReadyCount` do Amazon MQ. O worker passa
  a maior parte do tempo **esperando APIs externas**, então a CPU fica baixa mesmo com
  milhares de tarefas na fila. O sinal certo é o *backlog*. (No Kubernetes, o equivalente
  é o KEDA, em `infra/k8s/overlays/producao/keda-worker.yaml`.)

## 6. Custo aproximado (homologação, sa-east-1)

Ordem de grandeza, para conversa e não para orçamento: NAT gateway (~US$ 35), RDS t4g.micro
(~US$ 20), ElastiCache t4g.micro (~US$ 15), Amazon MQ t3.micro (~US$ 30), ALB (~US$ 20) e
Fargate (~US$ 30 a 60). Total por volta de **US$ 150 a 200/mês**. O NAT e o MQ são os primeiros
candidatos a otimizar (VPC endpoints para ECR/Secrets Manager; SQS no lugar de MQ, se o
time aceitar trocar de broker).

## 7. Perguntas prováveis

- **"O que acontece se duas pessoas rodarem `apply` ao mesmo tempo?"** O lock no DynamoDB
  bloqueia a segunda até a primeira terminar.
- **"Como você faria vários ambientes?"** Um state por ambiente (`key` diferente no
  backend.hcl) com o mesmo código e `ambiente = "producao"` no tfvars. Para muitos
  ambientes/contas: workspaces ou Terragrunt.
- **"E se alguém mudar algo na mão pelo console?"** Isso é *drift*: o próximo `plan` mostra
  a diferença e o `apply` volta ao que está no código. Dá para rodar `plan` agendado no CI
  para detectar.
- **"Como importar um recurso que já existe?"** Bloco `import { to = ..., id = ... }` (Terraform ≥ 1.5) e depois `plan`.
- **"Módulo próprio ou da comunidade?"** A VPC usa o módulo da comunidade (muito testado).
  O resto está explícito para ficar didático. Num time, viraria um módulo interno
  `servico-ecs` reutilizado por vários projetos.

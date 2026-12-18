# Atalhos de desenvolvimento. Funcionam no Windows (PowerShell/cmd), Linux e Mac:
# as receitas não dependem de shell específico (a lógica maior fica em scripts/*.py).
#
#   make up-dev     sobe TUDO localmente, espera ficar saudável e roda a demonstração
#   make down-dev   derruba o ambiente
.DEFAULT_GOAL := up-dev
.PHONY: up-dev up-dev-sem-demo down-dev limpar logs demo instalar lint formatar testes cobertura migrar infra-validar k8s-validar

# ---------------------------------------------------------------- ambiente local
up-dev:          ## ambiente completo + demo + abre o Swagger no navegador
	uv run python scripts/subir_dev.py

up-dev-sem-demo: ## só sobe o ambiente
	uv run python scripts/subir_dev.py --sem-demo --sem-navegador

down-dev:        ## derruba os containers (mantém os dados do Postgres)
	docker compose down --remove-orphans

limpar:          ## derruba e APAGA os dados (volume do Postgres)
	docker compose down --remove-orphans --volumes

logs:            ## acompanha os logs da api, do worker e das notificações
	docker compose logs -f api worker notificacoes

demo:            ## roda a jornada completa de novo contra o ambiente no ar
	uv run python scripts/demo.py

# ---------------------------------------------------------------- qualidade
instalar:        ## dependências + hooks de pre-commit
	uv sync
	uv run pre-commit install

lint:            ## ruff (lint + formatação) e mypy
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

formatar:
	uv run ruff check --fix .
	uv run ruff format .

testes:          ## pytest com cobertura (sobe Postgres/Redis via testcontainers)
	uv run pytest --cov

cobertura:       ## relatório HTML em htmlcov/
	uv run pytest --cov --cov-report=html

migrar:          ## nova migração: make migrar m="descricao"
	uv run alembic revision --autogenerate -m "$(m)"

# ---------------------------------------------------------------- infraestrutura
infra-validar:   ## terraform fmt + validate (sem credenciais AWS)
	terraform -chdir=infra/terraform fmt -check -recursive
	terraform -chdir=infra/terraform init -backend=false -input=false
	terraform -chdir=infra/terraform validate

k8s-validar:     ## renderiza os overlays do kustomize (falha se houver erro)
	kubectl kustomize infra/k8s/overlays/local -o .k8s-local.yaml
	kubectl kustomize infra/k8s/overlays/producao -o .k8s-producao.yaml

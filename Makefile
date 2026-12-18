# Atalhos de desenvolvimento. No Windows, rode via Git Bash/WSL ou copie os comandos.
.PHONY: instalar lint formatar tipos testes cobertura subir descer logs demo migrar infra-validar k8s-validar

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

subir:           ## ambiente completo (api, worker, beat, notificações, simulador, infra)
	docker compose up -d --build

descer:
	docker compose down

logs:
	docker compose logs -f api worker notificacoes

demo:            ## jornada completa contra o ambiente rodando
	uv run python scripts/demo.py

migrar:          ## nova migração: make migrar m="descricao"
	uv run alembic revision --autogenerate -m "$(m)"

infra-validar:   ## terraform fmt + validate (sem credenciais AWS)
	cd infra/terraform && terraform fmt -check -recursive && terraform init -backend=false && terraform validate

k8s-validar:     ## renderiza os overlays do kustomize
	kubectl kustomize infra/k8s/overlays/local > /dev/null
	kubectl kustomize infra/k8s/overlays/producao > /dev/null

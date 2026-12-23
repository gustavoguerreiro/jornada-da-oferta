# syntax=docker/dockerfile:1.7
# Uma única imagem para todos os processos (api, worker, beat, notificações, simulador):
# o comando muda, o artefato é o mesmo. Build multi-stage para a imagem final ficar enxuta.

ARG PYTHON_VERSION=3.12

# ---------------------------------------------------------------- build
FROM python:${PYTHON_VERSION}-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# Primeiro só as dependências: camada cacheada enquanto o lock não mudar.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY README.md alembic.ini ./
COPY src ./src
COPY migrations ./migrations
# --reinstall-package: o wheel do próprio projeto nunca vem do cache do uv
# (sem isso, mudanças em src/ podiam não entrar na imagem).
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --reinstall-package jornada-da-oferta

# ---------------------------------------------------------------- runtime
FROM python:${PYTHON_VERSION}-slim AS runtime
# UID numérico de propósito: com runAsNonRoot, o Kubernetes só consegue confirmar que o
# usuário não é root pelo número. Com `USER app` o pod nem inicia (CreateContainerConfigError).
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --home /app --no-create-home app
WORKDIR /app
COPY --from=build --chown=app:app /app/.venv /app/.venv
COPY --from=build --chown=app:app /app/alembic.ini /app/alembic.ini
COPY --from=build --chown=app:app /app/migrations /app/migrations
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://localhost:8000/saude/vivo', timeout=2)" || exit 1
# --timeout-keep-alive 75: maior que o idle timeout do ALB (60 s). Com o padrão do uvicorn
# (5 s), o servidor fecha conexões que o balanceador ainda considera abertas -> 502 intermitente.
CMD ["uvicorn", "jornada.api.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-keep-alive", "75"]

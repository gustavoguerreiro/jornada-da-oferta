"""Sobe o ambiente completo localmente e roda a demonstração (alvo `make up-dev`).

1. Confere se o Docker está rodando.
2. Escolhe portas livres no host (se a 8000 estiver ocupada, usa a próxima livre etc.).
3. `docker compose up -d --build --wait`: só segue quando tudo estiver saudável.
4. Roda scripts/demo.py contra a API e abre a documentação no navegador.

Opções: --sem-demo, --sem-navegador.
As portas escolhidas ficam em .env.dev (lido pelo `make demo`).
"""

import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO_PORTAS = RAIZ / ".env.dev"

# variável do docker-compose.yml -> porta preferida
PORTAS_PREFERIDAS = {
    "API_PORTA": 8000,
    "SIMULADOR_PORTA": 8081,
    "POSTGRES_PORTA": 5432,
    "REDIS_PORTA": 6379,
    "RABBITMQ_PORTA": 5672,
    "RABBITMQ_PAINEL_PORTA": 15672,
}


def passo(texto: str) -> None:
    print(f"\n\033[1;36m>> {texto}\033[0m", flush=True)


def porta_ocupada(porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def escolher_portas() -> dict[str, str]:
    escolhidas: dict[str, str] = {}
    usadas: set[int] = set()
    for variavel, preferida in PORTAS_PREFERIDAS.items():
        if variavel in os.environ:  # quem chamou pode forçar uma porta
            escolhidas[variavel] = os.environ[variavel]
            continue
        porta = preferida
        while porta_ocupada(porta) or porta in usadas:
            porta += 1
        usadas.add(porta)
        escolhidas[variavel] = str(porta)
        if porta != preferida:
            print(f"   porta {preferida} ocupada: {variavel}={porta}")
    return escolhidas


def rodar(comando: list[str], env: dict[str, str] | None = None) -> None:
    resultado = subprocess.run(comando, cwd=RAIZ, env=env, check=False)  # noqa: S603
    if resultado.returncode != 0:
        sys.exit(f"\nFalhou: {' '.join(comando)} (código {resultado.returncode})")


def main() -> None:
    argumentos = set(sys.argv[1:])

    passo("Verificando o Docker")
    if subprocess.run(["docker", "info"], capture_output=True, check=False).returncode != 0:  # noqa: S607
        sys.exit("O Docker não está rodando. Abra o Docker Desktop e tente de novo.")

    passo("Parando um ambiente anterior, se houver (os dados do Postgres são mantidos)")
    rodar(["docker", "compose", "down", "--remove-orphans"])

    passo("Escolhendo portas livres")
    portas = escolher_portas()
    ARQUIVO_PORTAS.write_text(
        "".join(f"{k}={v}\n" for k, v in portas.items())
        + f"API_URL=http://localhost:{portas['API_PORTA']}\n",
        encoding="utf-8",
    )
    env = {**os.environ, **portas}

    passo("Construindo a imagem e subindo os serviços (a primeira vez demora alguns minutos)")
    inicio = time.monotonic()
    rodar(["docker", "compose", "up", "-d", "--build", "--wait", "--wait-timeout", "300"], env)
    print(f"   tudo saudável em {time.monotonic() - inicio:.0f}s")
    rodar(["docker", "compose", "ps", "--format", "table {{.Service}}\t{{.Status}}"], env)

    api = f"http://localhost:{portas['API_PORTA']}"
    if "--sem-demo" not in argumentos:
        passo("Rodando a demonstração da jornada completa")
        rodar([sys.executable, str(RAIZ / "scripts" / "demo.py")], {**env, "API_URL": api})

    if "--sem-navegador" not in argumentos:
        webbrowser.open(f"{api}/docs")

    print(f"""
\033[1;32mAmbiente no ar!\033[0m
  API (Swagger)      {api}/docs
  RabbitMQ (painel)  http://localhost:{portas["RABBITMQ_PAINEL_PORTA"]}   usuário/senha: jornada / jornada
  Simulador          http://localhost:{portas["SIMULADOR_PORTA"]}/docs

  make demo          roda a demonstração de novo
  make logs          acompanha api, worker e notificações
  make down-dev      derruba tudo
""")


if __name__ == "__main__":
    main()

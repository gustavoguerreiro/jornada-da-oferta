"""Ambiente do Alembic (modo assíncrono, com asyncpg)."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection

from jornada.config import obter_configuracoes
from jornada.db import criar_engine
from jornada.modelos import Base

config = context.config
if config.config_file_name is not None:
    # disable_existing_loggers=False: não silenciar os loggers da aplicação (ex.: nos testes)
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def url_banco() -> str:
    return config.attributes.get("database_url") or obter_configuracoes().database_url


def rodar_offline() -> None:
    context.configure(url=url_banco(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _migrar(conexao: Connection) -> None:
    context.configure(connection=conexao, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def rodar_online() -> None:
    engine = criar_engine(url_banco(), sem_pool=True)
    async with engine.connect() as conexao:
        await conexao.run_sync(_migrar)
    await engine.dispose()


if context.is_offline_mode():
    rodar_offline()
else:
    asyncio.run(rodar_online())

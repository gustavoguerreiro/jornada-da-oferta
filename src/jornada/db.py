"""Engine e sessões do banco."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool


def criar_engine(url: str, *, sem_pool: bool = False) -> AsyncEngine:
    """Cria a engine.

    `sem_pool=True` é usado nos workers do Celery: cada tarefa roda o código assíncrono
    em um event loop novo (`asyncio.run`), e conexões de pool ficam presas ao loop que
    as criou. Com NullPool cada tarefa abre e fecha as próprias conexões.
    """
    if sem_pool:
        return create_async_engine(url, poolclass=NullPool)
    return create_async_engine(url, pool_size=10, max_overflow=10, pool_pre_ping=True)


def criar_fabrica_sessoes(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False: objetos continuam legíveis após o commit (útil nas respostas).
    return async_sessionmaker(engine, expire_on_commit=False)

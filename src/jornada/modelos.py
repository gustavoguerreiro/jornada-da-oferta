"""Modelos ORM (SQLAlchemy 2.0, estilo tipado)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from jornada.dominio import Material, StatusColeta, StatusOferta, StatusProposta

CONVENCAO_NOMES = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    pass


Base.metadata.naming_convention = CONVENCAO_NOMES


def _enum(tipo: type[Any], nome: str) -> Enum:
    # native_enum=False: grava como VARCHAR + CHECK; evolui sem ALTER TYPE no Postgres.
    return Enum(
        tipo,
        name=nome,
        native_enum=False,
        create_constraint=True,
        length=40,
        validate_strings=True,
    )


def _agora() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Gerador(Base):
    """Empresa que gera o resíduo e publica ofertas."""

    __tablename__ = "geradores"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    nome: Mapped[str] = mapped_column(String(200))
    cnpj: Mapped[str] = mapped_column(String(14), unique=True)
    email: Mapped[str] = mapped_column(String(200))
    criado_em: Mapped[datetime] = _agora()


class Comprador(Base):
    """Reciclador/comprador que faz propostas e coleta o resíduo."""

    __tablename__ = "compradores"
    __table_args__ = (
        Index("ix_compradores_localizacao", "latitude", "longitude"),
        # GIN permite que "materiais_aceitos @> ARRAY['PAPELAO']" use índice.
        Index("ix_compradores_materiais", "materiais_aceitos", postgresql_using="gin"),
        CheckConstraint("avaliacao BETWEEN 0 AND 5", name="avaliacao_entre_0_e_5"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    nome: Mapped[str] = mapped_column(String(200))
    cnpj: Mapped[str] = mapped_column(String(14), unique=True)
    email: Mapped[str] = mapped_column(String(200))
    materiais_aceitos: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    capacidade_mensal_kg: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    raio_atuacao_km: Mapped[float] = mapped_column(Float)
    avaliacao: Mapped[float] = mapped_column(Float, default=3.0)
    ativo: Mapped[bool] = mapped_column(default=True)
    criado_em: Mapped[datetime] = _agora()


class Oferta(Base):
    __tablename__ = "ofertas"
    __table_args__ = (
        Index("ix_ofertas_status_material", "status", "material"),
        CheckConstraint("quantidade_kg > 0", name="quantidade_positiva"),
        CheckConstraint("preco_minimo_kg >= 0", name="preco_minimo_nao_negativo"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    gerador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("geradores.id"), index=True)
    material: Mapped[Material] = mapped_column(_enum(Material, "material"))
    quantidade_kg: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    preco_minimo_kg: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    cep: Mapped[str] = mapped_column(String(8))

    # Preenchidos de forma assíncrona pelo enriquecimento
    logradouro: Mapped[str | None] = mapped_column(String(200))
    bairro: Mapped[str | None] = mapped_column(String(120))
    cidade: Mapped[str | None] = mapped_column(String(120))
    uf: Mapped[str | None] = mapped_column(String(2))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    preco_referencia_kg: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    status: Mapped[StatusOferta] = mapped_column(
        _enum(StatusOferta, "status_oferta"), default=StatusOferta.PENDENTE_ENRIQUECIMENTO
    )
    motivo_rejeicao: Mapped[str | None] = mapped_column(String(300))
    proposta_aceita_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("propostas.id", use_alter=True)
    )
    coleta_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("coletas.id"), index=True)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Optimistic locking: o SQLAlchemy inclui "WHERE versao = :v" em todo UPDATE.
    versao: Mapped[int] = mapped_column(Integer, default=1)
    criado_em: Mapped[datetime] = _agora()
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __mapper_args__ = {"version_id_col": versao}  # noqa: RUF012


class Proposta(Base):
    __tablename__ = "propostas"
    __table_args__ = (
        UniqueConstraint("oferta_id", "comprador_id", name="uq_propostas_oferta_comprador"),
        # Defesa em profundidade: o banco garante no máximo UMA proposta aceita por oferta,
        # mesmo que um bug na aplicação tente aceitar duas.
        Index(
            "uq_propostas_uma_aceita_por_oferta",
            "oferta_id",
            unique=True,
            postgresql_where=text("status = 'ACEITA'"),
        ),
        CheckConstraint("preco_kg > 0", name="preco_positivo"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    oferta_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ofertas.id"), index=True)
    comprador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("compradores.id"), index=True)
    preco_kg: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    status: Mapped[StatusProposta] = mapped_column(
        _enum(StatusProposta, "status_proposta"), default=StatusProposta.PENDENTE
    )
    decidida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_em: Mapped[datetime] = _agora()


class SugestaoComprador(Base):
    """Resultado do algoritmo de matching: compradores mais indicados para a oferta."""

    __tablename__ = "sugestoes_compradores"

    oferta_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ofertas.id"), primary_key=True)
    comprador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("compradores.id"), primary_key=True)
    posicao: Mapped[int] = mapped_column(Integer)
    pontuacao: Mapped[float] = mapped_column(Float)
    distancia_km: Mapped[float | None] = mapped_column(Float)


class Coleta(Base):
    __tablename__ = "coletas"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    comprador_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("compradores.id"), index=True)
    data_prevista: Mapped[date] = mapped_column(Date)
    capacidade_caminhao_kg: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    carga_total_kg: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    distancia_total_km: Mapped[float] = mapped_column(Float)
    # Ordem de visita: lista de ids de oferta (o depósito do comprador é início e fim)
    rota: Mapped[list[str]] = mapped_column(JSONB)
    status: Mapped[StatusColeta] = mapped_column(
        _enum(StatusColeta, "status_coleta"), default=StatusColeta.AGENDADA
    )
    numero_mtr: Mapped[str | None] = mapped_column(String(40), unique=True)
    criado_em: Mapped[datetime] = _agora()


class EventoOutbox(Base):
    """Transactional outbox: o evento é gravado na MESMA transação da mudança de estado.

    Um relay (tarefa periódica do Celery) publica os pendentes no RabbitMQ. Assim nunca
    existe "mudou no banco mas o evento se perdeu" nem "publicou evento de algo que deu
    rollback".
    """

    __tablename__ = "eventos_outbox"
    __table_args__ = (
        Index(
            "ix_eventos_outbox_pendentes",
            "id",
            postgresql_where=text("publicado_em IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    evento_id: Mapped[uuid.UUID] = mapped_column(unique=True, default=uuid.uuid4)
    tipo: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    criado_em: Mapped[datetime] = _agora()
    publicado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tentativas: Mapped[int] = mapped_column(Integer, default=0)


class Notificacao(Base):
    """Gravada pelo serviço de notificações (consumidor do RabbitMQ)."""

    __tablename__ = "notificacoes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # unique em evento_id + destinatário = consumidor idempotente (at-least-once -> efeito único)
    evento_id: Mapped[uuid.UUID]
    destinatario_tipo: Mapped[str] = mapped_column(String(20))
    destinatario_id: Mapped[uuid.UUID] = mapped_column(index=True)
    tipo_evento: Mapped[str] = mapped_column(String(80))
    mensagem: Mapped[str] = mapped_column(String(500))
    criado_em: Mapped[datetime] = _agora()

    __table_args__ = (
        UniqueConstraint("evento_id", "destinatario_id", name="uq_notificacoes_evento_dest"),
    )

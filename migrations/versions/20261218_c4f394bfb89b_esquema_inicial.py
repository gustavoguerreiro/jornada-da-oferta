"""esquema inicial

Revision ID: c4f394bfb89b
Revises:
Create Date: 2026-12-18 17:13:04.508837
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c4f394bfb89b"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "compradores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("nome", sa.String(length=200), nullable=False),
        sa.Column("cnpj", sa.String(length=14), nullable=False),
        sa.Column("email", sa.String(length=200), nullable=False),
        sa.Column("materiais_aceitos", postgresql.ARRAY(sa.String(length=40)), nullable=False),
        sa.Column("capacidade_mensal_kg", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("raio_atuacao_km", sa.Float(), nullable=False),
        sa.Column("avaliacao", sa.Float(), nullable=False),
        sa.Column("ativo", sa.Boolean(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "avaliacao BETWEEN 0 AND 5", name=op.f("ck_compradores_avaliacao_entre_0_e_5")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compradores")),
        sa.UniqueConstraint("cnpj", name=op.f("uq_compradores_cnpj")),
    )
    op.create_index(
        "ix_compradores_localizacao", "compradores", ["latitude", "longitude"], unique=False
    )
    op.create_index(
        "ix_compradores_materiais",
        "compradores",
        ["materiais_aceitos"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "eventos_outbox",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("evento_id", sa.Uuid(), nullable=False),
        sa.Column("tipo", sa.String(length=80), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("publicado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tentativas", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_eventos_outbox")),
        sa.UniqueConstraint("evento_id", name=op.f("uq_eventos_outbox_evento_id")),
    )
    op.create_index(
        "ix_eventos_outbox_pendentes",
        "eventos_outbox",
        ["id"],
        unique=False,
        postgresql_where=sa.text("publicado_em IS NULL"),
    )
    op.create_table(
        "geradores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("nome", sa.String(length=200), nullable=False),
        sa.Column("cnpj", sa.String(length=14), nullable=False),
        sa.Column("email", sa.String(length=200), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_geradores")),
        sa.UniqueConstraint("cnpj", name=op.f("uq_geradores_cnpj")),
    )
    op.create_table(
        "notificacoes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("evento_id", sa.Uuid(), nullable=False),
        sa.Column("destinatario_tipo", sa.String(length=20), nullable=False),
        sa.Column("destinatario_id", sa.Uuid(), nullable=False),
        sa.Column("tipo_evento", sa.String(length=80), nullable=False),
        sa.Column("mensagem", sa.String(length=500), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notificacoes")),
        sa.UniqueConstraint("evento_id", "destinatario_id", name="uq_notificacoes_evento_dest"),
    )
    op.create_index(
        op.f("ix_notificacoes_destinatario_id"), "notificacoes", ["destinatario_id"], unique=False
    )
    op.create_table(
        "coletas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("comprador_id", sa.Uuid(), nullable=False),
        sa.Column("data_prevista", sa.Date(), nullable=False),
        sa.Column("capacidade_caminhao_kg", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("carga_total_kg", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("distancia_total_km", sa.Float(), nullable=False),
        sa.Column("rota", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "AGENDADA",
                "MTR_EMITIDO",
                "CONCLUIDA",
                name="status_coleta",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("numero_mtr", sa.String(length=40), nullable=True),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["comprador_id"], ["compradores.id"], name=op.f("fk_coletas_comprador_id_compradores")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coletas")),
        sa.UniqueConstraint("numero_mtr", name=op.f("uq_coletas_numero_mtr")),
    )
    op.create_index(op.f("ix_coletas_comprador_id"), "coletas", ["comprador_id"], unique=False)
    op.create_table(
        "ofertas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("gerador_id", sa.Uuid(), nullable=False),
        sa.Column(
            "material",
            sa.Enum(
                "PAPELAO",
                "PAPEL_BRANCO",
                "PLASTICO_PET",
                "PLASTICO_PEAD",
                "ALUMINIO",
                "SUCATA_FERROSA",
                "VIDRO",
                "OLEO_COZINHA",
                name="material",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("quantidade_kg", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("preco_minimo_kg", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("cep", sa.String(length=8), nullable=False),
        sa.Column("logradouro", sa.String(length=200), nullable=True),
        sa.Column("bairro", sa.String(length=120), nullable=True),
        sa.Column("cidade", sa.String(length=120), nullable=True),
        sa.Column("uf", sa.String(length=2), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("preco_referencia_kg", sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "PENDENTE_ENRIQUECIMENTO",
                "ABERTA",
                "ACEITA",
                "COLETA_AGENDADA",
                "CONCLUIDA",
                "CANCELADA",
                "REJEITADA",
                name="status_oferta",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("motivo_rejeicao", sa.String(length=300), nullable=True),
        sa.Column("proposta_aceita_id", sa.Uuid(), nullable=True),
        sa.Column("coleta_id", sa.Uuid(), nullable=True),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("versao", sa.Integer(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "preco_minimo_kg >= 0", name=op.f("ck_ofertas_preco_minimo_nao_negativo")
        ),
        sa.CheckConstraint("quantidade_kg > 0", name=op.f("ck_ofertas_quantidade_positiva")),
        sa.ForeignKeyConstraint(
            ["coleta_id"], ["coletas.id"], name=op.f("fk_ofertas_coleta_id_coletas")
        ),
        sa.ForeignKeyConstraint(
            ["gerador_id"], ["geradores.id"], name=op.f("fk_ofertas_gerador_id_geradores")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ofertas")),
    )
    op.create_index(op.f("ix_ofertas_coleta_id"), "ofertas", ["coleta_id"], unique=False)
    op.create_index(op.f("ix_ofertas_gerador_id"), "ofertas", ["gerador_id"], unique=False)
    op.create_index("ix_ofertas_status_material", "ofertas", ["status", "material"], unique=False)
    op.create_table(
        "propostas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("oferta_id", sa.Uuid(), nullable=False),
        sa.Column("comprador_id", sa.Uuid(), nullable=False),
        sa.Column("preco_kg", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "PENDENTE",
                "ACEITA",
                "RECUSADA",
                name="status_proposta",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column("decidida_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("preco_kg > 0", name=op.f("ck_propostas_preco_positivo")),
        sa.ForeignKeyConstraint(
            ["comprador_id"], ["compradores.id"], name=op.f("fk_propostas_comprador_id_compradores")
        ),
        sa.ForeignKeyConstraint(
            ["oferta_id"], ["ofertas.id"], name=op.f("fk_propostas_oferta_id_ofertas")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_propostas")),
        sa.UniqueConstraint("oferta_id", "comprador_id", name="uq_propostas_oferta_comprador"),
    )
    op.create_index(op.f("ix_propostas_comprador_id"), "propostas", ["comprador_id"], unique=False)
    op.create_index(op.f("ix_propostas_oferta_id"), "propostas", ["oferta_id"], unique=False)
    op.create_index(
        "uq_propostas_uma_aceita_por_oferta",
        "propostas",
        ["oferta_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACEITA'"),
    )
    # FK circular (ofertas <-> propostas): criada depois que as duas tabelas existem.
    op.create_foreign_key(
        op.f("fk_ofertas_proposta_aceita_id_propostas"),
        "ofertas",
        "propostas",
        ["proposta_aceita_id"],
        ["id"],
    )
    op.create_table(
        "sugestoes_compradores",
        sa.Column("oferta_id", sa.Uuid(), nullable=False),
        sa.Column("comprador_id", sa.Uuid(), nullable=False),
        sa.Column("posicao", sa.Integer(), nullable=False),
        sa.Column("pontuacao", sa.Float(), nullable=False),
        sa.Column("distancia_km", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["comprador_id"],
            ["compradores.id"],
            name=op.f("fk_sugestoes_compradores_comprador_id_compradores"),
        ),
        sa.ForeignKeyConstraint(
            ["oferta_id"], ["ofertas.id"], name=op.f("fk_sugestoes_compradores_oferta_id_ofertas")
        ),
        sa.PrimaryKeyConstraint("oferta_id", "comprador_id", name=op.f("pk_sugestoes_compradores")),
    )


def downgrade() -> None:
    op.drop_table("sugestoes_compradores")
    op.drop_constraint(
        op.f("fk_ofertas_proposta_aceita_id_propostas"), "ofertas", type_="foreignkey"
    )
    op.drop_index(
        "uq_propostas_uma_aceita_por_oferta",
        table_name="propostas",
        postgresql_where=sa.text("status = 'ACEITA'"),
    )
    op.drop_index(op.f("ix_propostas_oferta_id"), table_name="propostas")
    op.drop_index(op.f("ix_propostas_comprador_id"), table_name="propostas")
    op.drop_table("propostas")
    op.drop_index("ix_ofertas_status_material", table_name="ofertas")
    op.drop_index(op.f("ix_ofertas_gerador_id"), table_name="ofertas")
    op.drop_index(op.f("ix_ofertas_coleta_id"), table_name="ofertas")
    op.drop_table("ofertas")
    op.drop_index(op.f("ix_coletas_comprador_id"), table_name="coletas")
    op.drop_table("coletas")
    op.drop_index(op.f("ix_notificacoes_destinatario_id"), table_name="notificacoes")
    op.drop_table("notificacoes")
    op.drop_table("geradores")
    op.drop_index(
        "ix_eventos_outbox_pendentes",
        table_name="eventos_outbox",
        postgresql_where=sa.text("publicado_em IS NULL"),
    )
    op.drop_table("eventos_outbox")
    op.drop_index("ix_compradores_materiais", table_name="compradores", postgresql_using="gin")
    op.drop_index("ix_compradores_localizacao", table_name="compradores")
    op.drop_table("compradores")

"""Esquemas Pydantic de entrada/saída da API (contrato HTTP)."""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from jornada.dominio import Material, StatusColeta, StatusOferta, StatusProposta

Kg = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
PrecoKg = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=4)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]


def _somente_digitos(valor: str, tamanho: int, nome: str) -> str:
    digitos = re.sub(r"\D", "", valor)
    if len(digitos) != tamanho:
        raise ValueError(f"{nome} deve ter {tamanho} dígitos")
    return digitos


class Saida(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- geradores / compradores
class GeradorCriar(BaseModel):
    nome: str = Field(min_length=2, max_length=200)
    cnpj: str
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

    @field_validator("cnpj")
    @classmethod
    def _cnpj(cls, v: str) -> str:
        return _somente_digitos(v, 14, "CNPJ")


class GeradorSaida(Saida):
    id: uuid.UUID
    nome: str
    cnpj: str
    email: str


class CompradorCriar(GeradorCriar):
    materiais_aceitos: list[Material] = Field(min_length=1)
    capacidade_mensal_kg: Kg
    latitude: Latitude
    longitude: Longitude
    raio_atuacao_km: float = Field(gt=0, le=2000)
    avaliacao: float = Field(default=3.0, ge=0, le=5)


class CompradorSaida(GeradorSaida):
    materiais_aceitos: list[Material]
    capacidade_mensal_kg: Decimal
    latitude: float
    longitude: float
    raio_atuacao_km: float
    avaliacao: float
    ativo: bool


# ---------------------------------------------------------------- ofertas
class OfertaCriar(BaseModel):
    gerador_id: uuid.UUID
    material: Material
    quantidade_kg: Kg
    preco_minimo_kg: PrecoKg
    cep: str
    # Opcional: se o front já geolocalizou, evitamos chamadas externas.
    latitude: Latitude | None = None
    longitude: Longitude | None = None

    @field_validator("cep")
    @classmethod
    def _cep(cls, v: str) -> str:
        return _somente_digitos(v, 8, "CEP")


class OfertaSaida(Saida):
    id: uuid.UUID
    gerador_id: uuid.UUID
    material: Material
    quantidade_kg: Decimal
    preco_minimo_kg: Decimal
    preco_referencia_kg: Decimal | None
    cep: str
    logradouro: str | None
    bairro: str | None
    cidade: str | None
    uf: str | None
    latitude: float | None
    longitude: float | None
    status: StatusOferta
    motivo_rejeicao: str | None
    proposta_aceita_id: uuid.UUID | None
    coleta_id: uuid.UUID | None
    expira_em: datetime
    criado_em: datetime
    versao: int


class PaginaOfertas(BaseModel):
    itens: list[OfertaSaida]
    total: int
    limite: int
    deslocamento: int


class SugestaoSaida(Saida):
    comprador_id: uuid.UUID
    posicao: int
    pontuacao: float
    distancia_km: float | None


# ---------------------------------------------------------------- propostas
class PropostaCriar(BaseModel):
    comprador_id: uuid.UUID
    preco_kg: Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=4)]


class PropostaSaida(Saida):
    id: uuid.UUID
    oferta_id: uuid.UUID
    comprador_id: uuid.UUID
    preco_kg: Decimal
    status: StatusProposta
    criado_em: datetime


# ---------------------------------------------------------------- coletas
class PlanejarColetas(BaseModel):
    comprador_id: uuid.UUID
    capacidade_caminhao_kg: Kg
    data_prevista: date


class ColetaSaida(Saida):
    id: uuid.UUID
    comprador_id: uuid.UUID
    data_prevista: date
    capacidade_caminhao_kg: Decimal
    carga_total_kg: Decimal
    distancia_total_km: float
    rota: list[uuid.UUID]
    status: StatusColeta
    numero_mtr: str | None


class PlanejamentoSaida(BaseModel):
    coletas: list[ColetaSaida]
    ofertas_sem_coordenadas: list[uuid.UUID]


# ---------------------------------------------------------------- notificações / erros
class NotificacaoSaida(Saida):
    id: int
    tipo_evento: str
    mensagem: str
    criado_em: datetime


class Erro(BaseModel):
    codigo: str
    mensagem: str

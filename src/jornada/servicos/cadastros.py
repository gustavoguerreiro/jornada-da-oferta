"""Cadastro de geradores e compradores."""

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from jornada.dominio import Conflito, NaoEncontrado
from jornada.esquemas import CompradorCriar, GeradorCriar
from jornada.modelos import Comprador, Gerador


async def criar_gerador(sessao: AsyncSession, dados: GeradorCriar) -> Gerador:
    gerador = Gerador(**dados.model_dump())
    try:
        async with sessao.begin():
            sessao.add(gerador)
    except IntegrityError as exc:
        raise Conflito("Já existe um gerador com este CNPJ.") from exc
    return gerador


async def criar_comprador(sessao: AsyncSession, dados: CompradorCriar) -> Comprador:
    valores = dados.model_dump()
    valores["materiais_aceitos"] = [m.value for m in dados.materiais_aceitos]
    comprador = Comprador(**valores)
    try:
        async with sessao.begin():
            sessao.add(comprador)
    except IntegrityError as exc:
        raise Conflito("Já existe um comprador com este CNPJ.") from exc
    return comprador


async def obter_comprador(sessao: AsyncSession, comprador_id: uuid.UUID) -> Comprador:
    comprador = await sessao.get(Comprador, comprador_id)
    if comprador is None:
        raise NaoEncontrado("Comprador não encontrado.")
    return comprador

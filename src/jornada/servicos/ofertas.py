"""Casos de uso da oferta: criação, enriquecimento, matching, consulta e cancelamento."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jornada.algoritmos.geo import Ponto, caixa_delimitadora
from jornada.algoritmos.matching import Candidato, LoteOfertado, melhores_compradores
from jornada.dominio import NaoEncontrado, StatusOferta, StatusProposta, validar_transicao
from jornada.esquemas import OfertaCriar
from jornada.eventos import registrar_evento
from jornada.integracoes.enderecos import ServicoEnderecos
from jornada.integracoes.http import ErroIntegracao
from jornada.integracoes.parceiros import ServicoCotacao
from jornada.modelos import Comprador, Gerador, Oferta, Proposta, SugestaoComprador

logger = logging.getLogger(__name__)


async def criar_oferta(sessao: AsyncSession, dados: OfertaCriar, dias_validade: int) -> Oferta:
    async with sessao.begin():
        if await sessao.get(Gerador, dados.gerador_id) is None:
            raise NaoEncontrado("Gerador não encontrado.")
        oferta = Oferta(
            **dados.model_dump(),
            status=StatusOferta.PENDENTE_ENRIQUECIMENTO,
            expira_em=datetime.now(UTC) + timedelta(days=dias_validade),
        )
        sessao.add(oferta)
        await sessao.flush()  # gera o id antes de montar o evento
        registrar_evento(
            sessao,
            "oferta.criada",
            {
                "oferta_id": oferta.id,
                "gerador_id": oferta.gerador_id,
                "material": oferta.material,
                "quantidade_kg": oferta.quantidade_kg,
            },
        )
    return oferta


async def obter_oferta(sessao: AsyncSession, oferta_id: uuid.UUID) -> Oferta:
    oferta = await sessao.get(Oferta, oferta_id)
    if oferta is None:
        raise NaoEncontrado("Oferta não encontrada.")
    return oferta


async def listar_ofertas(
    sessao: AsyncSession,
    *,
    status: StatusOferta | None = None,
    material: str | None = None,
    gerador_id: uuid.UUID | None = None,
    limite: int = 20,
    deslocamento: int = 0,
) -> tuple[list[Oferta], int]:
    filtros = []
    if status is not None:
        filtros.append(Oferta.status == status)
    if material is not None:
        filtros.append(Oferta.material == material)
    if gerador_id is not None:
        filtros.append(Oferta.gerador_id == gerador_id)

    total = await sessao.scalar(select(func.count()).select_from(Oferta).where(*filtros)) or 0
    itens = await sessao.scalars(
        select(Oferta)
        .where(*filtros)
        .order_by(Oferta.criado_em.desc(), Oferta.id)
        .limit(limite)
        .offset(deslocamento)
    )
    return list(itens), total


async def enriquecer_oferta(
    sessoes: async_sessionmaker[AsyncSession],
    oferta_id: uuid.UUID,
    enderecos: ServicoEnderecos,
    cotacao: ServicoCotacao,
) -> StatusOferta | None:
    """Completa endereço, coordenadas e preço de referência e abre a oferta.

    As chamadas externas ficam FORA da transação: segurar lock de linha esperando HTTP
    de terceiros é receita para contenção e deadlock. Depois, uma transação curta trava
    a linha, confere de novo o estado (alguém pode ter cancelado nesse meio tempo) e aplica.
    Reexecutar é seguro (idempotente): se a oferta já saiu de PENDENTE, nada acontece.
    """
    async with sessoes() as sessao:
        oferta = await sessao.get(Oferta, oferta_id)
        if oferta is None or oferta.status != StatusOferta.PENDENTE_ENRIQUECIMENTO:
            return None
        cep, material = oferta.cep, oferta.material
        coordenadas_informadas = oferta.latitude is not None and oferta.longitude is not None

    # Endereço é essencial: erro transitório sobe e o Celery tenta de novo.
    endereco = await enderecos.buscar_endereco(cep)

    coordenadas = None
    if endereco is not None and not coordenadas_informadas:
        coordenadas = await enderecos.buscar_coordenadas(endereco)

    # Cotação é acessória: se o parceiro estiver fora, a oferta abre mesmo assim
    # (degradação graciosa) e o preço de referência fica vazio.
    preco_referencia: Decimal | None = None
    if endereco is not None:
        try:
            preco_referencia = await cotacao.preco_referencia_kg(material)
        except ErroIntegracao:
            logger.warning("Cotação indisponível; oferta %s abre sem referência", oferta_id)

    async with sessoes() as sessao, sessao.begin():
        oferta = await sessao.get(Oferta, oferta_id, with_for_update=True)
        if oferta is None or oferta.status != StatusOferta.PENDENTE_ENRIQUECIMENTO:
            return None

        if endereco is None:
            validar_transicao(oferta.status, StatusOferta.REJEITADA)
            oferta.status = StatusOferta.REJEITADA
            oferta.motivo_rejeicao = f"CEP {cep} não encontrado."
            registrar_evento(
                sessao,
                "oferta.rejeitada",
                {
                    "oferta_id": oferta.id,
                    "gerador_id": oferta.gerador_id,
                    "motivo": oferta.motivo_rejeicao,
                },
            )
            return oferta.status

        oferta.logradouro = endereco["logradouro"]
        oferta.bairro = endereco["bairro"]
        oferta.cidade = endereco["cidade"]
        oferta.uf = endereco["uf"]
        if coordenadas is not None:
            oferta.latitude = coordenadas["latitude"]
            oferta.longitude = coordenadas["longitude"]
        oferta.preco_referencia_kg = preco_referencia
        validar_transicao(oferta.status, StatusOferta.ABERTA)
        oferta.status = StatusOferta.ABERTA
        registrar_evento(
            sessao,
            "oferta.aberta",
            {
                "oferta_id": oferta.id,
                "gerador_id": oferta.gerador_id,
                "material": oferta.material,
                "cidade": oferta.cidade,
                "uf": oferta.uf,
                "preco_referencia_kg": preco_referencia,
            },
        )
        return oferta.status


async def calcular_matching(
    sessao: AsyncSession, oferta_id: uuid.UUID, k: int
) -> list[SugestaoComprador]:
    async with sessao.begin():
        oferta = await sessao.get(Oferta, oferta_id)
        if oferta is None:
            raise NaoEncontrado("Oferta não encontrada.")
        if oferta.status != StatusOferta.ABERTA:
            return []

        local = (
            Ponto(oferta.latitude, oferta.longitude)
            if oferta.latitude is not None and oferta.longitude is not None
            else None
        )
        consulta = select(Comprador).where(
            Comprador.ativo.is_(True),
            Comprador.materiais_aceitos.contains([oferta.material.value]),
        )
        if local is not None:
            # Pré-filtro geográfico no banco: só traz quem pode estar dentro do maior raio.
            raio_maximo = await sessao.scalar(select(func.max(Comprador.raio_atuacao_km)))
            lat_min, lat_max, lon_min, lon_max = caixa_delimitadora(local, raio_maximo or 0)
            consulta = consulta.where(
                Comprador.latitude.between(lat_min, lat_max),
                Comprador.longitude.between(lon_min, lon_max),
            )
        compradores = list(await sessao.scalars(consulta))
        comprometido = await _capacidade_comprometida_no_mes(sessao, [c.id for c in compradores])

        candidatos = [
            Candidato(
                comprador_id=c.id,
                materiais_aceitos=frozenset(c.materiais_aceitos),
                local=Ponto(c.latitude, c.longitude),
                raio_atuacao_km=c.raio_atuacao_km,
                avaliacao=c.avaliacao,
                capacidade_disponivel_kg=float(
                    c.capacidade_mensal_kg - comprometido.get(c.id, Decimal(0))
                ),
            )
            for c in compradores
        ]
        lote = LoteOfertado(oferta.material.value, float(oferta.quantidade_kg), local)
        melhores = melhores_compradores(lote, candidatos, k)

        await sessao.execute(
            delete(SugestaoComprador).where(SugestaoComprador.oferta_id == oferta.id)
        )
        sugestoes = [
            SugestaoComprador(
                oferta_id=oferta.id,
                comprador_id=s.comprador_id,
                posicao=posicao,
                pontuacao=s.pontuacao,
                distancia_km=None if s.distancia_km is None else round(s.distancia_km, 2),
            )
            for posicao, s in enumerate(melhores, start=1)
        ]
        sessao.add_all(sugestoes)
        registrar_evento(
            sessao,
            "matching.concluido",
            {
                "oferta_id": oferta.id,
                "gerador_id": oferta.gerador_id,
                "material": oferta.material,
                "quantidade_kg": oferta.quantidade_kg,
                "compradores": [s.comprador_id for s in sugestoes],
            },
        )
    return sugestoes


async def _capacidade_comprometida_no_mes(
    sessao: AsyncSession, comprador_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    """Quantos kg cada comprador já comprou (propostas aceitas) no mês corrente."""
    if not comprador_ids:
        return {}
    inicio_mes = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    linhas = await sessao.execute(
        select(Proposta.comprador_id, func.sum(Oferta.quantidade_kg))
        .join(Oferta, Oferta.id == Proposta.oferta_id)
        .where(
            Proposta.comprador_id.in_(comprador_ids),
            Proposta.status == StatusProposta.ACEITA,
            Proposta.decidida_em >= inicio_mes,
        )
        .group_by(Proposta.comprador_id)
    )
    return dict(linhas.all())


async def listar_sugestoes(sessao: AsyncSession, oferta_id: uuid.UUID) -> list[SugestaoComprador]:
    await obter_oferta(sessao, oferta_id)
    return list(
        await sessao.scalars(
            select(SugestaoComprador)
            .where(SugestaoComprador.oferta_id == oferta_id)
            .order_by(SugestaoComprador.posicao)
        )
    )


async def cancelar_oferta(sessao: AsyncSession, oferta_id: uuid.UUID) -> Oferta:
    async with sessao.begin():
        oferta = await sessao.get(Oferta, oferta_id, with_for_update=True)
        if oferta is None:
            raise NaoEncontrado("Oferta não encontrada.")
        validar_transicao(oferta.status, StatusOferta.CANCELADA)
        oferta.status = StatusOferta.CANCELADA
        await sessao.execute(
            update(Proposta)
            .where(Proposta.oferta_id == oferta_id, Proposta.status != StatusProposta.RECUSADA)
            .values(status=StatusProposta.RECUSADA, decidida_em=func.now())
        )
        registrar_evento(
            sessao, "oferta.cancelada", {"oferta_id": oferta.id, "gerador_id": oferta.gerador_id}
        )
    return oferta

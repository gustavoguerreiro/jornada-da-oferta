"""Regras puras do domínio: enums, máquina de estados da oferta e erros de negócio.

Nada aqui conhece banco, HTTP ou fila: são regras testáveis isoladamente.
"""

from enum import StrEnum


class Material(StrEnum):
    PAPELAO = "PAPELAO"
    PAPEL_BRANCO = "PAPEL_BRANCO"
    PLASTICO_PET = "PLASTICO_PET"
    PLASTICO_PEAD = "PLASTICO_PEAD"
    ALUMINIO = "ALUMINIO"
    SUCATA_FERROSA = "SUCATA_FERROSA"
    VIDRO = "VIDRO"
    OLEO_COZINHA = "OLEO_COZINHA"


class StatusOferta(StrEnum):
    PENDENTE_ENRIQUECIMENTO = "PENDENTE_ENRIQUECIMENTO"
    ABERTA = "ABERTA"
    ACEITA = "ACEITA"
    COLETA_AGENDADA = "COLETA_AGENDADA"
    CONCLUIDA = "CONCLUIDA"
    CANCELADA = "CANCELADA"
    REJEITADA = "REJEITADA"  # falhou na validação/enriquecimento (ex.: CEP inexistente)


class StatusProposta(StrEnum):
    PENDENTE = "PENDENTE"
    ACEITA = "ACEITA"
    RECUSADA = "RECUSADA"


class StatusColeta(StrEnum):
    AGENDADA = "AGENDADA"
    MTR_EMITIDO = "MTR_EMITIDO"
    CONCLUIDA = "CONCLUIDA"


# Máquina de estados da oferta: de -> conjunto de destinos permitidos.
TRANSICOES_OFERTA: dict[StatusOferta, frozenset[StatusOferta]] = {
    StatusOferta.PENDENTE_ENRIQUECIMENTO: frozenset(
        {StatusOferta.ABERTA, StatusOferta.REJEITADA, StatusOferta.CANCELADA}
    ),
    StatusOferta.ABERTA: frozenset({StatusOferta.ACEITA, StatusOferta.CANCELADA}),
    StatusOferta.ACEITA: frozenset({StatusOferta.COLETA_AGENDADA, StatusOferta.CANCELADA}),
    StatusOferta.COLETA_AGENDADA: frozenset({StatusOferta.CONCLUIDA}),
    StatusOferta.CONCLUIDA: frozenset(),
    StatusOferta.CANCELADA: frozenset(),
    StatusOferta.REJEITADA: frozenset(),
}


class ErroDominio(Exception):
    """Erro de regra de negócio. `codigo` é estável e vai para a resposta HTTP."""

    codigo = "erro_dominio"
    status_http = 422

    def __init__(self, mensagem: str) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem


class NaoEncontrado(ErroDominio):
    codigo = "nao_encontrado"
    status_http = 404


class Conflito(ErroDominio):
    codigo = "conflito"
    status_http = 409


class TransicaoInvalida(Conflito):
    codigo = "transicao_invalida"


class LimiteExcedido(ErroDominio):
    codigo = "limite_excedido"
    status_http = 429


def validar_transicao(atual: StatusOferta, destino: StatusOferta) -> None:
    if destino not in TRANSICOES_OFERTA[atual]:
        raise TransicaoInvalida(f"Oferta não pode ir de {atual} para {destino}.")

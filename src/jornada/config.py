"""Configuração da aplicação, lida de variáveis de ambiente (12-factor)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Configuracoes(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="JORNADA_", extra="ignore")

    ambiente: str = "local"
    nivel_log: str = "INFO"

    # Infraestrutura
    database_url: str = "postgresql+asyncpg://jornada:jornada@localhost:5432/jornada"
    redis_url: str = "redis://localhost:6379/0"
    rabbitmq_url: str = "amqp://jornada:jornada@localhost:5672//"
    celery_result_backend: str = "redis://localhost:6379/1"

    # Integrações externas
    viacep_url: str = "https://viacep.com.br/ws"
    brasilapi_url: str = "https://brasilapi.com.br/api"
    simulador_url: str = "http://localhost:8081"
    http_timeout_segundos: float = 5.0
    intervalo_nominatim_ms: int = 1100  # política de uso: no máximo 1 req/s

    # Cache (segundos)
    ttl_cache_cep: int = 60 * 60 * 24 * 7  # CEP quase nunca muda
    ttl_cache_cep_invalido: int = 60 * 60  # cache negativo
    ttl_cache_cotacao: int = 60 * 10
    ttl_idempotencia: int = 60 * 60 * 24

    # Regras de negócio
    matching_top_k: int = 5
    limite_propostas_por_minuto: int = 10
    dias_validade_oferta: int = 15

    # Eventos (transactional outbox)
    exchange_eventos: str = "jornada.eventos"
    intervalo_relay_outbox_segundos: float = 2.0
    lote_relay_outbox: int = 100


@lru_cache
def obter_configuracoes() -> Configuracoes:
    return Configuracoes()

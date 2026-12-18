"""Logging estruturado em JSON, com id de requisição propagado via contextvars."""

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime

id_requisicao: ContextVar[str] = ContextVar("id_requisicao", default="-")


class FormatadorJson(logging.Formatter):
    def format(self, registro: logging.LogRecord) -> str:
        dados = {
            "ts": datetime.fromtimestamp(registro.created, UTC).isoformat(),
            "nivel": registro.levelname,
            "logger": registro.name,
            "msg": registro.getMessage(),
            "request_id": id_requisicao.get(),
        }
        if registro.exc_info:
            dados["exc"] = self.formatException(registro.exc_info)
        return json.dumps(dados, ensure_ascii=False)


def configurar_logs(nivel: str = "INFO") -> None:
    raiz = logging.getLogger()
    if any(isinstance(h.formatter, FormatadorJson) for h in raiz.handlers):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(FormatadorJson())
    raiz.handlers = [handler]
    raiz.setLevel(nivel)
    # Logs de acesso do uvicorn duplicariam o middleware.
    logging.getLogger("uvicorn.access").disabled = True

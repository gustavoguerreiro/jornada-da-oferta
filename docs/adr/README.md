# Architecture Decision Records

Cada ADR registra uma decisão: o contexto, o que foi decidido, as alternativas e as
consequências. O objetivo é que alguém novo no time entenda o *porquê*, não só o *como*.

| # | Decisão |
|---|---|
| [0001](0001-monolito-modular-e-servico-de-notificacoes.md) | Monólito modular + um microsserviço de notificações |
| [0002](0002-transactional-outbox.md) | Eventos de domínio com transactional outbox |
| [0003](0003-concorrencia-no-aceite.md) | Concorrência no aceite: lock pessimista + índice único parcial + idempotência |
| [0004](0004-celery-com-codigo-assincrono.md) | Celery executando código assíncrono |
| [0005](0005-geocodificacao.md) | Geocodificação: Nominatim primeiro, BrasilAPI como fallback |
| [0006](0006-roteirizacao-heuristica.md) | Roteirização com heurísticas (Clarke-Wright + 2-opt) |
| [0007](0007-enums-como-varchar.md) | Enums como VARCHAR + CHECK, não ENUM nativo |

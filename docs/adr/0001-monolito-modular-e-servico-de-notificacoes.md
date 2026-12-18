# 0001 · Monólito modular + um microsserviço de notificações

**Status:** aceita

## Contexto
A vaga cita RabbitMQ "para comunicação entre microsserviços". Ao mesmo tempo, quebrar um
domínio pequeno em muitos serviços cria custo operacional (deploys, contratos, consistência
distribuída) sem benefício proporcional.

## Decisão
- O núcleo da jornada (ofertas, propostas, coletas) é um **monólito modular**: API e
  workers compartilham código e banco, com camadas bem separadas (`dominio` → `servicos`
  → `api`/`worker`).
- **Notificações** é um serviço separado, que só conversa com o resto por **eventos no
  RabbitMQ** (exchange topic `jornada.eventos`). Ele não chama a API nem importa regras
  do núcleo. Só conhece o formato dos eventos.

## Alternativas
- *Um serviço por agregado (ofertas, propostas, coletas)*: o aceite de proposta precisa
  mudar oferta e propostas atomicamente. Separar exigiria saga/compensação para algo que
  hoje é uma transação local.
- *Tudo num processo só*: perderia a demonstração (e o benefício real) do desacoplamento
  por eventos para efeitos colaterais.

## Consequências
- O ponto de extração futura fica explícito: qualquer consumidor novo (faturamento,
  analytics, ESG) se pluga no exchange sem mudar o núcleo.
- **Atalho consciente:** o serviço de notificações grava na tabela `notificacoes` do mesmo
  Postgres, e a API expõe a leitura. Num cenário real ele teria banco próprio e API
  própria (ou enviaria e-mail/webhook diretamente).

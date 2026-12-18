# Security groups = firewall por recurso. A regra é "menor privilégio": cada camada só
# aceita tráfego da camada imediatamente anterior.
#   internet -> ALB (80/443) -> app (8000) -> Postgres (5432) / Redis (6379) / RabbitMQ (5671)

resource "aws_security_group" "alb" {
  name        = "${local.prefixo}-alb"
  description = "Entrada publica HTTP/HTTPS no load balancer"
  vpc_id      = module.vpc.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "alb_http" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_ingress_rule" "alb_https" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "alb_saida" {
  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

resource "aws_security_group" "app" {
  name        = "${local.prefixo}-app"
  description = "Tarefas ECS (api, worker, beat, notificacoes)"
  vpc_id      = module.vpc.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "app_do_alb" {
  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

# Saída liberada: as tarefas chamam APIs externas e serviços AWS.
resource "aws_vpc_security_group_egress_rule" "app_saida" {
  security_group_id = aws_security_group.app.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

# Um SG por dependência, cada um aceitando SOMENTE o SG da aplicação.
resource "aws_security_group" "dados" {
  for_each = { postgres = 5432, redis = 6379, rabbitmq = 5671 }

  name        = "${local.prefixo}-${each.key}"
  description = "${each.key} acessivel apenas pelas tarefas da aplicacao"
  vpc_id      = module.vpc.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "dados_da_app" {
  for_each = { postgres = 5432, redis = 6379, rabbitmq = 5671 }

  security_group_id            = aws_security_group.dados[each.key].id
  referenced_security_group_id = aws_security_group.app.id
  ip_protocol                  = "tcp"
  from_port                    = each.value
  to_port                      = each.value
}

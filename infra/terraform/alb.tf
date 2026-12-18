# Application Load Balancer: único ponto público. Distribui as requisições entre as
# tarefas da API e só manda tráfego para quem passa no health check (/saude/pronto).

resource "aws_lb" "api" {
  name                       = local.prefixo
  load_balancer_type         = "application"
  subnets                    = module.vpc.public_subnets
  security_groups            = [aws_security_group.alb.id]
  drop_invalid_header_fields = true
}

resource "aws_lb_target_group" "api" {
  name        = "${local.prefixo}-api"
  port        = 8000
  protocol    = "HTTP"
  target_type = "ip" # Fargate: cada tarefa tem o próprio IP na VPC
  vpc_id      = module.vpc.vpc_id

  # Tempo para drenar conexões antes de remover uma tarefa (deploy sem derrubar requisição).
  deregistration_delay = 30

  health_check {
    path                = "/saude/pronto"
    healthy_threshold   = 2
    unhealthy_threshold = 3
    interval            = 15
    timeout             = 5
    matcher             = "200"
  }
}

locals {
  tem_https = var.certificado_acm_arn != ""
}

# HTTP: redireciona para HTTPS quando há certificado; sem certificado, serve direto.
resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.api.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = local.tem_https ? "redirect" : "forward"
    target_group_arn = local.tem_https ? null : aws_lb_target_group.api.arn

    dynamic "redirect" {
      for_each = local.tem_https ? [1] : []
      content {
        port        = "443"
        protocol    = "HTTPS"
        status_code = "HTTP_301"
      }
    }
  }
}

resource "aws_lb_listener" "https" {
  count = local.tem_https ? 1 : 0

  load_balancer_arn = aws_lb.api.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.certificado_acm_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
}

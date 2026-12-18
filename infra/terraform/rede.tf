# Rede: VPC em 2 zonas de disponibilidade (AZs).
# - Sub-redes PÚBLICAS: só o load balancer (ALB) e o NAT gateway.
# - Sub-redes PRIVADAS: tarefas ECS, Postgres, Redis e RabbitMQ. Nada aqui tem IP público;
#   a saída para a internet (ViaCEP, Nominatim...) passa pelo NAT.
data "aws_availability_zones" "disponiveis" {
  state = "available"
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.16"

  name = local.prefixo
  cidr = var.cidr_vpc
  azs  = slice(data.aws_availability_zones.disponiveis.names, 0, 2)

  public_subnets  = [cidrsubnet(var.cidr_vpc, 8, 0), cidrsubnet(var.cidr_vpc, 8, 1)]
  private_subnets = [cidrsubnet(var.cidr_vpc, 8, 10), cidrsubnet(var.cidr_vpc, 8, 11)]

  enable_nat_gateway = true
  # Um NAT por AZ em produção (resiliência); um só em homologação (economia: ~US$ 32/mês cada).
  single_nat_gateway   = !local.producao
  enable_dns_hostnames = true
}

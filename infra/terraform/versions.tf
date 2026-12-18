# Versões fixadas: o mesmo código gera a mesma infraestrutura em qualquer máquina/CI.
terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Estado remoto no S3 com lock no DynamoDB: a equipe inteira (e o CI) compartilha o
  # mesmo estado, e dois `apply` simultâneos não se atropelam. Configuração parcial,
  # informada no init:  terraform init -backend-config=backend.hcl
  backend "s3" {}
}

provider "aws" {
  region = var.regiao

  # Tags aplicadas em TODOS os recursos: custo por projeto/ambiente no Cost Explorer.
  default_tags {
    tags = {
      projeto        = "jornada-da-oferta"
      ambiente       = var.ambiente
      gerenciado_por = "terraform"
    }
  }
}

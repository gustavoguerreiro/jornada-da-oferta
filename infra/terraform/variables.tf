variable "regiao" {
  description = "Região AWS (sa-east-1 = São Paulo)."
  type        = string
  default     = "sa-east-1"
}

variable "ambiente" {
  description = "Nome do ambiente: homologacao ou producao. Muda tamanhos e redundância."
  type        = string
  default     = "homologacao"

  validation {
    condition     = contains(["homologacao", "producao"], var.ambiente)
    error_message = "Use 'homologacao' ou 'producao'."
  }
}

variable "nome" {
  description = "Prefixo dos recursos."
  type        = string
  default     = "jornada"
}

variable "imagem" {
  description = "Imagem inicial (repositório ECR:tag). Deploys seguintes trocam a imagem pelo pipeline."
  type        = string
}

variable "cidr_vpc" {
  type    = string
  default = "10.20.0.0/16"
}

variable "api_tarefas_min" {
  type    = number
  default = 2
}

variable "api_tarefas_max" {
  type    = number
  default = 6
}

variable "worker_tarefas_min" {
  type    = number
  default = 1
}

variable "worker_tarefas_max" {
  type    = number
  default = 8
}

variable "classe_banco" {
  type    = string
  default = "db.t4g.micro"
}

variable "tipo_no_redis" {
  type    = string
  default = "cache.t4g.micro"
}

variable "tipo_instancia_mq" {
  type    = string
  default = "mq.t3.micro"
}

variable "certificado_acm_arn" {
  description = "Certificado TLS (ACM) para HTTPS no ALB. Vazio = só HTTP (não usar em produção)."
  type        = string
  default     = ""
}

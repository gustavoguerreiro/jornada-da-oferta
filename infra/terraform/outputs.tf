output "url_api" {
  description = "Endereço público da API (DNS do load balancer)."
  value       = "http${local.tem_https ? "s" : ""}://${aws_lb.api.dns_name}"
}

output "repositorio_ecr" {
  description = "Para onde o pipeline faz push da imagem."
  value       = aws_ecr_repository.app.repository_url
}

output "cluster_ecs" {
  value = aws_ecs_cluster.principal.name
}

output "segredo_app_arn" {
  value = aws_secretsmanager_secret.app.arn
}

output "endpoint_postgres" {
  value = aws_db_instance.postgres.address
}

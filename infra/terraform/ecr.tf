# Registro privado de imagens Docker. O pipeline de CI/CD faz push aqui.
resource "aws_ecr_repository" "app" {
  name                 = "${var.nome}/app"
  image_tag_mutability = "IMMUTABLE" # uma tag (= sha do commit) nunca é sobrescrita
  force_delete         = !local.producao

  image_scanning_configuration {
    scan_on_push = true # varredura de vulnerabilidades (CVE) a cada push
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

# Guarda só as 30 imagens mais recentes (custo de armazenamento).
resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Manter as 30 imagens mais recentes"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 30 }
      action       = { type = "expire" }
    }]
  })
}

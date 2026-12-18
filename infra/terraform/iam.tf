# Duas roles diferentes para cada tarefa ECS:
# - EXECUTION role: usada pelo agente do ECS ANTES de o container subir (baixar a imagem
#   do ECR, ler segredos, criar o stream de logs).
# - TASK role: as permissões do NOSSO código em execução. Hoje a aplicação não chama
#   nenhuma API AWS, então ela não tem nenhuma policy (menor privilégio). Se um dia
#   precisar gravar no S3, a permissão entra aqui.

data "aws_iam_policy_document" "assume_ecs" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "execucao" {
  name               = "${local.prefixo}-ecs-execucao"
  assume_role_policy = data.aws_iam_policy_document.assume_ecs.json
}

resource "aws_iam_role_policy_attachment" "execucao_basica" {
  role       = aws_iam_role.execucao.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# Leitura APENAS do segredo desta aplicação (não de qualquer segredo da conta).
data "aws_iam_policy_document" "ler_segredo" {
  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.app.arn]
  }
}

resource "aws_iam_role_policy" "execucao_segredo" {
  name   = "ler-segredo-app"
  role   = aws_iam_role.execucao.id
  policy = data.aws_iam_policy_document.ler_segredo.json
}

resource "aws_iam_role" "tarefa" {
  name               = "${local.prefixo}-ecs-tarefa"
  assume_role_policy = data.aws_iam_policy_document.assume_ecs.json
}

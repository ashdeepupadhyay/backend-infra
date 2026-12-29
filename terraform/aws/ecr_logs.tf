resource "aws_ecr_repository" "demo_app" {
  name                 = var.project_name
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_cloudwatch_log_group" "demo_app" {
  name              = "/ecs/${var.project_name}"
  retention_in_days = 14
}

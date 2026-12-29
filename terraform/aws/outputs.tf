output "vpc_id" {
  value = aws_vpc.main.id
}

output "ecr_repository_url" {
  value = aws_ecr_repository.demo_app.repository_url
}

output "alb_dns_name" {
  value = aws_lb.demo_app.dns_name
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.demo_app.name
}

output "ecs_service_name" {
  value = aws_ecs_service.demo_app.name
}

output "log_group_name" {
  value = aws_cloudwatch_log_group.demo_app.name
}

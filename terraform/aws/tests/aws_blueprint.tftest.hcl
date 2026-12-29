mock_provider "aws" {
  mock_resource "aws_lb" {
    defaults = {
      arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/demo-app-alb/1234567890abcdef"
    }
  }

  mock_resource "aws_lb_target_group" {
    defaults = {
      arn = "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/demo-app-tg/1234567890abcdef"
    }
  }

  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/demo-app-ecs-exec-role"
    }
  }
}

run "default_http_architecture" {
  command = apply

  assert {
    condition     = aws_ecr_repository.demo_app.image_tag_mutability == "IMMUTABLE"
    error_message = "ECR repository must enforce IMMUTABLE tags."
  }

  assert {
    condition     = aws_ecr_repository.demo_app.image_scanning_configuration[0].scan_on_push == true
    error_message = "ECR must enable scan_on_push."
  }

  assert {
    condition     = aws_ecs_service.demo_app.network_configuration[0].assign_public_ip == false
    error_message = "ECS tasks must run privately without public IPs."
  }

  assert {
    condition     = length(aws_ecs_service.demo_app.network_configuration[0].subnets) == 2
    error_message = "ECS tasks should span 2 private subnets."
  }

  assert {
    condition     = alltrue([for rule in aws_security_group.ecs.ingress : contains(rule.security_groups, aws_security_group.alb.id) && length(coalesce(rule.cidr_blocks, [])) == 0])
    error_message = "ECS security group must accept ingress ONLY from ALB security group."
  }

  assert {
    condition     = aws_lb.demo_app.idle_timeout == 60
    error_message = "ALB idle_timeout must stay 60s to match backend keep-alive guidance."
  }

  assert {
    condition     = aws_lb_target_group.demo_app.health_check[0].path == "/health"
    error_message = "ALB target group must probe /health."
  }

  assert {
    condition     = aws_appautoscaling_target.ecs.min_capacity == 2 && aws_appautoscaling_target.ecs.max_capacity == 5
    error_message = "Auto scaling must run between 2 and 5 tasks."
  }

  assert {
    condition     = aws_appautoscaling_policy.cpu.target_tracking_scaling_policy_configuration[0].scale_in_cooldown == 300
    error_message = "scale_in_cooldown should match K8s HPA 300s cooldown."
  }

  assert {
    condition     = length(aws_lb_listener.https) == 0
    error_message = "HTTPS listener should stay disabled when certificate_arn is empty."
  }
}

run "https_redirect_enabled" {
  command = apply

  variables {
    certificate_arn = "arn:aws:acm:us-east-1:123456789012:certificate/mock-cert-id"
  }

  assert {
    condition     = length(aws_lb_listener.https) == 1
    error_message = "HTTPS listener must be created when certificate_arn is provided."
  }

  assert {
    condition     = aws_lb_listener.http.default_action[0].type == "redirect"
    error_message = "HTTP listener must redirect to HTTPS when certificate_arn is provided."
  }

  assert {
    condition     = aws_lb_listener.http.default_action[0].redirect[0].status_code == "HTTP_301"
    error_message = "HTTP->HTTPS redirect must return HTTP_301."
  }
}

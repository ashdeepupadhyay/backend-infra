variable "project_name" {
  description = "Base name for all AWS resources."
  type        = string
  default     = "demo-app"
}

variable "aws_region" {
  description = "AWS region for the stack."
  type        = string
  default     = "us-east-1"
}

variable "image_tag" {
  description = "Immutable container image tag (prefer git commit SHA in prod)."
  type        = string
  default     = "latest"
}

variable "container_port" {
  description = "Port demo-app listens on inside the container."
  type        = number
  default     = 8000
}

variable "desired_count" {
  description = "Initial ECS task count."
  type        = number
  default     = 2
}

variable "min_capacity" {
  description = "Minimum ECS tasks for auto scaling."
  type        = number
  default     = 2
}

variable "max_capacity" {
  description = "Maximum ECS tasks for auto scaling."
  type        = number
  default     = 5
}

variable "cpu_target_value" {
  description = "Target average CPU utilization (%) for auto scaling."
  type        = number
  default     = 50
}

variable "slow_delay_sec" {
  description = "SLOW_DELAY_SEC env var passed to demo-app."
  type        = string
  default     = "2.0"
}

variable "certificate_arn" {
  description = "Optional ACM certificate ARN to enable HTTPS:443 and HTTP->HTTPS 301 redirect."
  type        = string
  default     = ""
}

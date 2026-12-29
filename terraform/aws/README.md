# AWS Terraform Blueprint (`terraform/aws/`)

Production-style Terraform translating every local lab in this repo into AWS resources—validated and **unit-tested locally with zero AWS account and \$0 cost** via Terraform's native `mock_provider "aws" {}`.

## Architecture

```mermaid
flowchart LR
    U["Internet Users"] -->|"HTTP :80 -> 301\nHTTPS :443 (ACM TLS 1.3)"| ALB["ALB (public subnets)\nidle_timeout = 60s"]
    ALB -->|"/health + :8000\n(only ALB SG allowed)"| ECS["ECS Fargate (private subnets)\n2..5 tasks @ 50% CPU"]
    ECS --> NAT["NAT Gateway\n(egress only)"]
    ECS -.-> CW["CloudWatch Logs\n/ecs/demo-app (14d)"]
    ECR["ECR (immutable tags,\nscan_on_push = true)"] -.-> ECS
```

## Request Flow: Local Setup vs. AWS (All Components)

```mermaid
flowchart TB
    subgraph LOCAL["Local Stack (Docker Compose / kind)"]
        LC["Browser / curl"] -->|"HTTP :8080 -> 301\nHTTPS :8443 (mkcert TLS 1.3)"| LN["Nginx Reverse Proxy\n(rate limit, cache, keepalive 60s)"]
        LN -->|"backend-net (private)\nHTTP/1.1 + /health"| LB["demo-app x2..5\n(Compose / kind HPA 300s)"]
        LB -.-> LL["JSON stdout logs\n+ Prometheus / Grafana / Jaeger"]
        LIMG["demo-app:latest\n+ GitHub Actions Trivy"] -.-> LB
    end

    subgraph AWS["AWS Stack (terraform/aws/)"]
        AC["Internet Users"] -->|"HTTP :80 -> 301\nHTTPS :443 (ACM TLS 1.3)"| AALB["ALB (public subnets)\nidle_timeout = 60s"]
        AALB -->|"private subnets, ALB SG only\nHTTP + /health"| AECS["ECS Fargate x2..5\n(Auto Scaling 50% CPU, 300s)"]
        AECS --> ANAT["NAT Gateway\n(outbound egress)"]
        AECS -.-> ACW["CloudWatch Logs (14d)\n(+ AMP / AMG / X-Ray)"]
        AECR["ECR (IMMUTABLE)\n+ scan_on_push"] -.-> AECS
    end
```

## Files

- [`providers.tf`](providers.tf) — Terraform `>= 1.7.0`, `hashicorp/aws ~> 5.0` (locked at `v5.100.0`).
- [`variables.tf`](variables.tf) — region, `image_tag`, `desired_count`/`min`/`max` (`2..5`), `cpu_target_value` (`50`), optional `certificate_arn`.
- [`network.tf`](network.tf) — VPC (`10.0.0.0/16`), IGW, 2 public + 2 private subnets, NAT Gateway, route tables, and tight security groups (ECS allows `:8000` **only** from `alb_sg`).
- [`ecr_logs.tf`](ecr_logs.tf) — ECR (`IMMUTABLE` tags + `scan_on_push = true`) and CloudWatch log group (`14` days).
- [`alb.tf`](alb.tf) — ALB (`idle_timeout = 60`), `/health` target group (`deregistration_delay = 30`), HTTP listener (`HTTP_301` redirect to `443` when `certificate_arn` is set), and TLS 1.3 HTTPS listener.
- [`ecs.tf`](ecs.tf) — ECS Cluster, least-privilege execution role (`jsonencode`), Fargate task (`256` CPU / `512` MB), service in private subnets (`assign_public_ip = false`, `ignore_changes = [desired_count]`), and Target Tracking auto scaling (`2 → 5`, `scale_in_cooldown = 300`).
- [`outputs.tf`](outputs.tf) — `vpc_id`, `ecr_repository_url`, `alb_dns_name`, `ecs_cluster_name`, `ecs_service_name`, `log_group_name`.
- [`tests/aws_blueprint.tftest.hcl`](tests/aws_blueprint.tftest.hcl) — native `terraform test` using `mock_provider "aws"` with mock ARNs.

## Verify Locally (No AWS Account Needed)

```sh
cd terraform/aws
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test
```

Verified output:
```text
Success! The configuration is valid.

tests/aws_blueprint.tftest.hcl... in progress
  run "default_http_architecture"... pass
  run "https_redirect_enabled"... pass
tests/aws_blueprint.tftest.hcl... tearing down
tests/aws_blueprint.tftest.hcl... pass

Success! 2 passed, 0 failed.
```

## How Every Local Lab Maps Here

| Local lab | AWS resource in `terraform/aws/` |
|---|---|
| `demo-app:latest` + Trivy CI | `aws_ecr_repository.demo_app` (`IMMUTABLE` + `scan_on_push`) |
| `backend-net` private bridge | 2 private subnets + NAT Gateway + `aws_security_group.ecs` |
| Nginx `80→443` + `mkcert` TLS | `aws_lb` + `aws_lb_listener` (`HTTP_301` redirect + TLS 1.3 ACM) |
| Nginx `keepalive` (`60s`) | `aws_lb.demo_app.idle_timeout = 60` (set app keep-alive to `65s`!) |
| Nginx JSON logs | `aws_cloudwatch_log_group.demo_app` (`awslogs` driver) |
| K8s HPA (`2 → 5`, `300s` cooldown) | `aws_appautoscaling_target` + `aws_appautoscaling_policy` |

## Real-World Gotchas Caught

1. **`mock_provider "aws"` needs realistic mock ARNs:** resources like `aws_lb_listener` and `aws_ecs_task_definition` validate ARN format (`arn:aws:...`). Add `mock_resource` blocks with valid mock ARNs inside `mock_provider "aws" {}`.
2. **`jsonencode` over `data.aws_iam_policy_document`:** works cleanly with `mock_provider` without extra `override_data` blocks.
3. **`ignore_changes = [desired_count]`:** prevents Terraform from fighting ECS auto scaling on every subsequent `apply`.
4. **Remote state in real AWS:** for team production, replace local state with an encrypted S3 backend (and native S3 lockfile or DynamoDB locking).

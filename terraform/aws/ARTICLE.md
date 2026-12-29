# Writing & Unit-Testing a Full AWS ECS Stack in Terraform—With Zero AWS Account

**Alternate Titles:**
- *Testing Production AWS Terraform for \$0 Using `mock_provider "aws" {}` and `terraform test`*
- *From Local Docker, Nginx & Kubernetes to Real AWS HCL (Validated in GitHub Actions)*

*Subtitle: Translating every local lab—private networks, TLS redirects, keep-alive timeouts, immutable ECR tags, and `2 → 5` autoscaling—into verified Terraform without spending a cent.*

---

In the previous lab, I used Terraform's Docker provider to experience real `plan → apply → drift → heal → destroy` on Docker Desktop.

Next, I wanted to write the **real production AWS architecture** matching every lab I built so far—even without an AWS account.

Turns out Terraform `1.7+` ships with **native `mock_provider` support inside `terraform test`**, meaning you can validate *and* unit-test real AWS security and architecture rules locally and in CI for **\$0**.

---

## 1. Translating Every Local Lab to AWS HCL

Inside `terraform/aws/`:

- **`network.tf`** — VPC (`10.0.0.0/16`), Internet Gateway, 2 public subnets (ALB + NAT), 2 private subnets (ECS tasks), NAT Gateway for egress, and tight security groups:
  - `alb_sg`: allows `80` / `443` from `0.0.0.0/0`.
  - `ecs_sg`: allows port `8000` **only from `alb_sg`**—never publicly exposed.
- **`ecr_logs.tf`** — ECR repo with **`IMMUTABLE` tags** and **`scan_on_push = true`** (managed Trivy!), plus a 14-day CloudWatch Log Group.
- **`alb.tf`** — Application Load Balancer with `idle_timeout = 60` (matching our Day 2 keep-alive rule: keep app keep-alive slightly longer, like `65s`), `/health` target group, and conditional `HTTP:80 → HTTPS:443` `HTTP_301` redirect when `certificate_arn` is supplied.
- **`ecs.tf`** — ECS Fargate cluster & service in private subnets (`assign_public_ip = false`), `ignore_changes = [desired_count]` so Terraform doesn't fight auto scaling, and Target Tracking scaling **`2 → 5` tasks at `50%` CPU** with **`scale_in_cooldown = 300`** (matching our K8s HPA 5-minute window!).

### Quick Map: Every Local Lab → AWS Resource
- `demo-app:latest` + Trivy CI scan → **`aws_ecr_repository.demo_app`** (`IMMUTABLE` + `scan_on_push`)
- Compose `backend-net` (private backends, no host ports) → **2 private subnets + NAT Gateway + `aws_security_group.ecs`**
- Nginx `80 → 443` redirect + `mkcert` TLS termination → **`aws_lb` + `aws_lb_listener`** (`HTTP_301` + TLS 1.3 ACM)
- Nginx `keepalive` (`60s` upstream timeout) → **`aws_lb.demo_app.idle_timeout = 60`** *(set backend keep-alive to `65s`)*
- Nginx JSON stdout logs → **`aws_cloudwatch_log_group.demo_app`** (`awslogs` driver)
- K8s `Deployment` + `HPA` (`2 → 5`, `300s` cooldown) → **`aws_ecs_service` + `aws_appautoscaling_policy`**

### Request Flow: Local vs. AWS (All Components)

```text
LOCAL (Docker Compose / kind)                 AWS (terraform/aws/)
─────────────────────────────                 ────────────────────
Browser / curl                                Internet Users
  │ HTTP :8080 (301) / HTTPS :8443 (mkcert)     │ HTTP :80 (301) / HTTPS :443 (ACM)
  ▼                                             ▼
Nginx Reverse Proxy                           ALB (2 public subnets, alb_sg)
  │ keepalive (60s) · /health · rate limit      │ idle_timeout=60s · /health TG
  │ backend-net (private bridge, no host port)  │ 2 private subnets (ecs_sg: ALB only)
  ▼                                             ▼
demo-app ×2 (K8s HPA: 2..5, 300s cooldown)    ECS Fargate ×2 (Auto Scaling: 2..5, 300s)
  ├── Outbound: direct container bridge         ├── Outbound: NAT Gateway (public subnet)
  ├── Logs: JSON stdout (Prometheus/Grafana)    ├── Logs: CloudWatch Logs (/ecs/demo-app, 14d)
  ├── Traces: OpenTelemetry → Jaeger            ├── Traces: ADOT → AWS X-Ray
  └── Image: demo-app:latest + Trivy CI         └── Image: ECR (IMMUTABLE + scan_on_push)
```

---

## 2. Unit-Testing Infrastructure With `mock_provider "aws" {}`

Instead of hoping HCL "looks right," `tests/aws_blueprint.tftest.hcl` asserts every invariant automatically:

- ECR enforces `IMMUTABLE` tags and `scan_on_push = true`.
- ECS tasks span 2 private subnets with `assign_public_ip = false`.
- `ecs_sg` accepts ingress **only** from `alb_sg`.
- ALB `idle_timeout == 60` and target group checks `/health`.
- Auto scaling runs `2..5` with `scale_in_cooldown == 300`.
- Setting `certificate_arn` creates the HTTPS listener and flips HTTP `:80` to an `HTTP_301` redirect!

### Two subtle `mock_provider` gotchas I hit
1. **Fake ARNs fail provider validation:** resources like `aws_lb_listener` validate that ARNs start with `arn:aws:...`. Adding 3 tiny `mock_resource` blocks (`aws_lb`, `aws_lb_target_group`, `aws_iam_role`) with realistic mock ARNs fixed it instantly.
2. **`data.aws_iam_policy_document` vs. `jsonencode`:** switching `assume_role_policy` to inline `jsonencode({...})` keeps the IAM policy clean and works seamlessly under mocks with no extra `override_data`.

---

## 3. Running It Locally (and in GitHub Actions)

```sh
cd terraform/aws
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test
```

Output:
```text
Success! The configuration is valid.

tests/aws_blueprint.tftest.hcl... in progress
  run "default_http_architecture"... pass
  run "https_redirect_enabled"... pass
tests/aws_blueprint.tftest.hcl... tearing down
tests/aws_blueprint.tftest.hcl... pass

Success! 2 passed, 0 failed.
```

And I added a 5th parallel job (**`Validate & Test Terraform`**) straight into `.github/workflows/ci.yml` so every future PR checks formatting, validity, and all architecture assertions automatically.

---

## What Remains Before Real AWS Production

Because this runs without a live AWS account, remember three things you'd add when deploying for real:
1. **Remote state:** store `terraform.tfstate` in an encrypted S3 bucket with locking (not on your laptop).
2. **ACM DNS validation & Route 53:** issue a real cert and pass its ARN via `certificate_arn`.
3. **App keep-alive timeout:** set Gunicorn/Uvicorn/Spring Boot keep-alive to `65s` (longer than ALB's `60s`).

*(Publishing note for Medium: delete the `Alternate Titles:` block before publishing, and optionally drop in a screenshot of `terraform test` passing + the 5-check green GitHub PR!)*

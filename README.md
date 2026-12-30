# backend-infra
Hands-on infrastructure labs.

## Labs

- [`demo-app/`](demo-app/README.md) — Zero-dependency Python backend, Docker fundamentals, request flow, layer inspection, and AWS mapping. ([Article draft](demo-app/ARTICLE.md))
- [`nginx/`](nginx/README.md) — Docker Compose with 2 private backends behind Nginx:
  - Lab 1: Round-robin & failover tuning ([Article](nginx/ARTICLE.md), [notes](nginx/notes.md))
  - Lab 2: Edge rate limiting & proxy caching ([Article](nginx/ARTICLE-rate-limit-cache.md))
  - Lab 3: Local HTTPS with `mkcert` & TLS termination ([Article](nginx/ARTICLE-https-tls.md))
  - Day 2: Upstream `HTTP/1.1` `keepalive`, `backlog=128`, & `TCP_NODELAY` ([Article](nginx/ARTICLE-keepalive-perf.md), [notes](nginx/notes-perf.md))
- [`observability/`](observability/README.md) — Structured JSON access logs, `nginx-prometheus-exporter` sidecar, Prometheus, and auto-provisioned Grafana dashboards. ([Article draft](observability/ARTICLE.md))
- [`k8s/`](k8s/README.md) — Local Kubernetes (`kind`) deploying `demo-app:latest` with Deployment, Service, Ingress, `metrics-server`, and live HPA autoscaling (`2 → 5` Pods). ([Article draft](k8s/ARTICLE.md))
- [`tracing/`](tracing/README.md) — Distributed tracing with OpenTelemetry + Jaeger (`gateway-service` → `demo-backend` via W3C `traceparent`). ([Article draft](tracing/ARTICLE.md))
- [`.github/workflows/ci.yml`](.github/workflows/ci.yml) — GitHub Actions CI/CD running `demo-app` unit tests, Compose validation, `kubeconform` K8s checks, SHA-tagged image build, and Trivy security scan on every push/PR. ([Notes](ci/README.md), [Article draft](ci/ARTICLE.md))
- [`terraform/docker/`](terraform/docker/README.md) — Live Terraform (`init → apply → drift → heal → destroy`) on Docker Desktop with \$0 cost. ([Article draft](terraform/docker/ARTICLE.md))
- [`terraform/aws/`](terraform/aws/README.md) — Production-style AWS ECS/ALB/ECR/VPC Terraform blueprint verified with `mock_provider "aws"` `terraform test` (\$0, no AWS account). ([Article draft](terraform/aws/ARTICLE.md))
- [`argocd/`](argocd/README.md) — Argo CD GitOps on `kind` syncing `k8s/` from GitHub with live self-healing drift (`selfHeal: true`). ([Article draft](argocd/ARTICLE.md))
- [`ansible/`](ansible/README.md) — Agentless Ansible over real SSH configuring 2 Alpine containers with Jinja2 templates, handlers, and verified idempotency (`changed=5 → changed=0`), plus **Semaphore UI** Web UI:
  - CLI lab: Agentless SSH & idempotency ([Article draft](ansible/ARTICLE.md))
  - Web UI lab: Semaphore UI vs. AWX ([Article draft](ansible/ARTICLE-semaphore-ui.md))
- [`deployments/`](deployments/README.md) — Practical implementation guide for **Recreate, Rolling, Blue-Green, and Canary** across Ansible, Nginx, Kubernetes, and AWS ECS/ALB + expand-and-contract DB migrations. ([Article draft](deployments/ARTICLE.md), [concept post](https://medium.com/@ashdeepupadhyay/4-deployment-strategies-in-4-lines-66e4d2c25ebd))

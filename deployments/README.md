# Deployment Strategies in Practice (`deployments/`)

Practical implementation guide for the 4 core deployment strategies across the **exact tools in this repo** — **Ansible**, **Nginx**, **Kubernetes** (with Argo CD / Argo Rollouts), and **AWS ECS + ALB (Terraform)**.

> **Companion concept post:** For the quick high-level refresher first, read [*4 Deployment Strategies in 4 Lines*](https://medium.com/@ashdeepupadhyay/4-deployment-strategies-in-4-lines-66e4d2c25ebd).

*(Note: snippets below are production-style reference configs mapped to real files in this repo — [`k8s/deployment.yaml`](../k8s/deployment.yaml), [`k8s/ingress.yaml`](../k8s/ingress.yaml), [`ansible/playbook.yml`](../ansible/playbook.yml), [`nginx/nginx.conf`](../nginx/nginx.conf), [`terraform/aws/ecs.tf`](../terraform/aws/ecs.tf), and [`terraform/aws/alb.tf`](../terraform/aws/alb.tf). They are documented guides rather than a separate running stack.)*

## Quick Comparison

| Strategy | Downtime | Compute Cost During Deploy | Rollback Speed | Best For |
|---|---|---|---|---|
| **Recreate** | Yes (brief) | 1x | Slow (redeploy old) | Dev/internal tools, breaking schema changes |
| **Rolling** | No | 1x (+`maxSurge`) | Medium (reverse rollout) | Default for most stateless APIs & services |
| **Blue/Green** | No | **2x** | **Instant** (flip LB/selector) | High-risk releases needing 1-second rollback |
| **Canary** | No | ~1.1x | Fast (drop weight to 0%) | Low blast-radius rollouts with Prometheus/Grafana alerts |

## Where the Strategy Is Actually Decided

```mermaid
flowchart LR
    APP["App Code (demo-app)\nNeeds /health + backward-compatible API/DB"]
    ORCH["Orchestrator / Config Tool\n• Ansible: serial / --limit\n• K8s: spec.strategy\n• ECS: deployment min/max + CodeDeploy"]
    TRAFFIC["Traffic Layer\n• Nginx upstream weight\n• Ingress-Nginx canary / Argo Rollouts\n• ALB weighted target groups"]
    OBS["Observability Gate\nPrometheus 5xx / p99 latency\n(auto-abort or rollback)"]
    APP --> ORCH --> TRAFFIC
    OBS -.-> TRAFFIC
```

Your app code doesn't pick Rolling vs. Canary — the **orchestrator and traffic router** do. Your app only needs:
1. Accurate `/health` readiness checks (like `demo-app`'s readiness probe in [`k8s/deployment.yaml`](../k8s/deployment.yaml)).
2. **Graceful shutdown** (`SIGTERM` draining in-flight requests before exit).
3. **Backward-compatible DB/API changes** while v1 and v2 serve traffic at the same time.

---

## 1. Recreate (Stop Old → Start New)

**Kubernetes** — replace `spec.strategy` in [`k8s/deployment.yaml`](../k8s/deployment.yaml):
```yaml
spec:
  replicas: 2
  strategy:
    type: Recreate
```
K8s terminates all v1 pods before creating any v2 pods. Simple, guaranteed only one version runs at a time, brief outage.

**Ansible** ([`ansible/playbook.yml`](../ansible/playbook.yml)) — stop Nginx/app on all hosts in `[web]` together, deploy v2, start again. No `serial:` limit.

---

## 2. Rolling Update (Batch-by-Batch, Zero Downtime)

**Kubernetes** (default) — add explicitly to [`k8s/deployment.yaml`](../k8s/deployment.yaml):
```yaml
spec:
  replicas: 4
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1        # up to 5 pods temporarily
      maxUnavailable: 0  # never drop below 4 healthy pods
```
*Rollback:* `kubectl rollout undo deployment/demo-app`

**Ansible** — add 2 lines at the top of the play in [`ansible/playbook.yml`](../ansible/playbook.yml):
```yaml
- name: Configure web servers with Nginx (rolling deploy)
  hosts: web
  serial: 1              # update 1 server at a time (or "25%" on larger fleets)
  max_fail_percentage: 0 # stop rollout immediately if 1 host fails /health
```
Because [`ansible/playbook.yml`](../ansible/playbook.yml) already ends with the `uri` `/health` check, Ansible halts the rollout automatically before touching `web2` if `web1` fails.

**AWS ECS Fargate** — add to `aws_ecs_service.demo_app` in [`terraform/aws/ecs.tf`](../terraform/aws/ecs.tf):
```hcl
deployment_minimum_healthy_percent = 100
deployment_maximum_percent         = 200

deployment_circuit_breaker {
  enable   = true
  rollback = true
}
```
Wait for the new task to pass the ALB `/health` check in [`terraform/aws/alb.tf`](../terraform/aws/alb.tf) before draining old tasks; auto-rollback if tasks keep failing.

---

## 3. Blue/Green (2 Identical Environments, Instant Flip)

**Kubernetes** — run two Deployments (`demo-app-blue` with `version: blue` and `demo-app-green` with `version: green`), both behind one `Service`:
```yaml
# Service switches ALL traffic instantly by changing one label:
selector:
  app: demo-app
  version: green  # flip back to "blue" for a 1-second rollback
```
*(In production with Argo CD, use **Argo Rollouts** with `strategy.blueGreen` so the flip + preview URL + auto-rollback are declarative in Git.)*

**Nginx** — point your proxy at either upstream block in [`nginx/nginx.conf`](../nginx/nginx.conf) and run `nginx -s reload` (zero dropped connections):
```nginx
upstream demo_blue  { server blue1:8000;  server blue2:8000;  }
upstream demo_green { server green1:8000; server green2:8000; }
# Change proxy_pass http://demo_blue -> http://demo_green and reload
```

**AWS ECS + ALB** — create a second `aws_lb_target_group` (`demo_app_green`) alongside [`terraform/aws/alb.tf`](../terraform/aws/alb.tf) and switch via **AWS CodeDeploy** (`ECSAllAtOnce`) or flip the listener's weighted `forward` block in Terraform:
```hcl
default_action {
  type = "forward"
  forward {
    target_group { arn = aws_lb_target_group.demo_blue.arn;  weight = 0 }
    target_group { arn = aws_lb_target_group.demo_green.arn; weight = 100 }
  }
}
```

---

## 4. Canary (Small Real Traffic Slice → Gradual Ramp)

**Kubernetes + Ingress-Nginx** — create a second Ingress mirroring [`k8s/ingress.yaml`](../k8s/ingress.yaml) pointing at `demo-app-canary`:
```yaml
metadata:
  name: demo-app-canary
  annotations:
    nginx.ingress.kubernetes.io/canary: "true"
    nginx.ingress.kubernetes.io/canary-weight: "10" # 10% of live traffic
```
Ramp `10 → 25 → 50 → 100` while watching your Prometheus/Grafana error rate and p99 latency ([`observability/`](../observability/README.md)). Set weight back to `0` to abort instantly.

*(For automated metric-gated ramps inside GitOps, pair Argo CD with **Argo Rollouts** `strategy.canary` + `AnalysisTemplate` querying Prometheus directly.)*

**Nginx** — weighted upstream servers in [`nginx/nginx.conf`](../nginx/nginx.conf):
```nginx
upstream demo_backend {
  server v1_backend:8000 weight=9; # 90%
  server v2_canary:8000  weight=1; # 10%
}
```

**Ansible** — target one canary host first from CLI or Semaphore UI (`--limit web1`), verify metrics, then run against `[web]`:
```sh
ansible-playbook -i inventory.ini playbook.yml --limit web1
```

**AWS ECS + ALB** — use **AWS CodeDeploy** (`ECSCanary10Percent5Minutes` or `ECSLinear10PercentEvery1Minute`) with CloudWatch alarms that auto-shift weight back to `blue` on 5xx spikes — or adjust `weight = 90` / `weight = 10` on two ALB target groups.

---

## Decoupling Deploy From Release: Feature Flags

- **Deployment** = putting v2 binaries onto servers (infra team / CI/CD).
- **Release** = turning a new feature *on* for users (product / config).
- Feature flags (LaunchDarkly, Unleash, AWS AppConfig) let you deploy code to 100% of pods safely and enable features for **internal testers → 5% → 100%** without redeploying.

## The #1 Gotcha: Database Migrations (Expand-and-Contract)

None of these strategies save you if **v2 drops/renames a column that v1 still reads** during a Rolling, Blue/Green, or Canary overlap.

1. **Expand:** add the new nullable column (`full_name`) alongside the old (`name`). Deploy app writing to *both*.
2. **Backfill:** copy old rows into the new column.
3. **Switch reads:** deploy v2 reading from `full_name`.
4. **Contract:** in a later release (once 0% of traffic runs v1), drop `name`.

## Interview Cheat Sheet

1. **Rolling vs. Blue/Green rollback:** Rolling has to re-roll old pods (takes time) and runs mixed versions; Blue/Green flips the LB/selector back in ~1 second (costs 2x compute during deploy).
2. **Why isn't a plain K8s `Deployment` enough for 10% Canary?** Replicas only give coarse ratios (e.g., 1 of 10 pods = 10%, 1 of 3 = 33%). For true % traffic splitting and auto-abort, use **Argo Rollouts**, **Ingress-Nginx canary annotations**, or a **Service Mesh**.
3. **How do you do safe rolling deploys in Ansible?** `serial: 1` (or `"25%"`) + `max_fail_percentage: 0` + a post-deploy `/health` check task.
4. **What makes Canary *actually* safe?** Observability + automatic rollback gates (Prometheus 5xx error rate, p99 latency, CloudWatch alarms)—otherwise it's just deploying bugs to 10% of users slower.
5. **Can a Rolling update run with zero downtime if `readinessProbe` is missing?** No—K8s/ALB will route traffic to new containers before they finish booting, causing 502s.

## Companion Article

- [ARTICLE.md](./ARTICLE.md) — Medium-ready draft linking to [*4 Deployment Strategies in 4 Lines*](https://medium.com/@ashdeepupadhyay/4-deployment-strategies-in-4-lines-66e4d2c25ebd).

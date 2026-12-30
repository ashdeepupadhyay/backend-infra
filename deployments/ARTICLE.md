# From 4 Lines to Production: Implementing Recreate, Rolling, Blue-Green, and Canary

**Alternate Titles:**
- *Where Deployment Strategies Actually Live: Ansible, Nginx, Kubernetes, and AWS ECS*
- *You Know the 4 Deployment Strategies — Here's the Exact Config That Runs Them*

*Subtitle: Practical, copy-pasteable configs showing where Recreate, Rolling, Blue-Green, and Canary are actually decided — across the exact backend-infra stack we built.*

---

In my earlier post, [4 Deployment Strategies in 4 Lines](https://medium.com/@ashdeepupadhyay/4-deployment-strategies-in-4-lines-66e4d2c25ebd), I summarized **Recreate**, **Rolling**, **Blue-Green**, and **Canary** conceptually.

The natural follow-up question in interviews and real teams is:

**"Okay — where do I actually *configure* that? In my Python/Java code? In Kubernetes? In Nginx? In Ansible? In AWS?"**

Short answer: **your app code doesn't decide the deployment strategy — your orchestrator and traffic router do.**

```text
App Code (demo-app)
  |-- exposes /health + drains SIGTERM + stays DB-compatible
  v
Orchestrator (Ansible / Kubernetes / AWS ECS)
  |-- decides HOW instances/pods are replaced
  v
Traffic Layer (Nginx / Ingress-Nginx / Argo Rollouts / AWS ALB)
  |-- decides WHO gets v1 vs. v2
  ^
Observability Gate (Prometheus / Grafana / CloudWatch Alarms)
  |-- decides whether to RAMP UP or ROLL BACK
```

Here's the exact config for all four strategies across the real tools in my `backend-infra` repo.

---

## 1. Recreate (Kill Old, Start New)

Brief downtime, dead simple, guarantees v1 and v2 never run together.

- **Kubernetes (`k8s/deployment.yaml`):**
```yaml
strategy:
  type: Recreate
```
- **Ansible (`ansible/playbook.yml`):** run without `serial:` — stop all hosts together, deploy v2, start all hosts.
- **When to use:** dev/internal tools or rare breaking changes where a short maintenance window is acceptable.

---

## 2. Rolling Update (Batch-by-Batch, Zero Downtime)

The default choice for most stateless APIs. No 2x compute bill, zero downtime.

- **Kubernetes (`k8s/deployment.yaml`):**
```yaml
strategy:
  type: RollingUpdate
  rollingUpdate:
    maxSurge: 1        # allow 1 extra pod during rollout
    maxUnavailable: 0  # never drop below desired healthy pods
```
Rollback: `kubectl rollout undo deployment/demo-app`.

- **Ansible (`ansible/playbook.yml`):** just two lines at the top of the play:
```yaml
serial: 1              # 1 server at a time (or "25%" for big fleets)
max_fail_percentage: 0 # stop immediately if /health fails
```
Because our playbook already runs a `uri` check against `http://127.0.0.1/health`, a bad deploy stops at `web1` before touching `web2`.

- **AWS ECS Fargate (`terraform/aws/ecs.tf`):**
```hcl
deployment_minimum_healthy_percent = 100
deployment_maximum_percent         = 200

deployment_circuit_breaker {
  enable   = true
  rollback = true
}
```
ECS keeps old tasks alive until new tasks pass the ALB `/health` check — and rolls back automatically if tasks keep crashing.

---

## 3. Blue-Green (Two Identical Stacks, 1-Second Flip)

Runs 100% old (`blue`) and 100% new (`green`) side by side. **2x compute cost** during deploy, **instant rollback**.

- **Kubernetes:** run `demo-app-blue` and `demo-app-green` Deployments, and switch your `Service` selector from `version: blue` to `version: green`. (With Argo CD in prod, **Argo Rollouts** automates this declaratively.)
- **Nginx (`nginx/nginx.conf`):** define `upstream demo_blue` and `upstream demo_green`, flip `proxy_pass`, and run `nginx -s reload` (zero dropped requests).
- **AWS ECS + ALB (`terraform/aws/alb.tf`):** attach two target groups (`demo_blue`, `demo_green`) and shift weights `100/0` → `0/100` (via **AWS CodeDeploy** `ECSAllAtOnce` or Terraform listener weights).

---

## 4. Canary (Tiny Real Traffic Slice → Gradual Ramp)

Lowest blast radius — *if* you actually monitor metrics while ramping.

- **Kubernetes + Ingress-Nginx (`k8s/ingress.yaml`):**
```yaml
metadata:
  name: demo-app-canary
  annotations:
    nginx.ingress.kubernetes.io/canary: "true"
    nginx.ingress.kubernetes.io/canary-weight: "10"
```
Ramp `10 → 25 → 50 → 100` while watching Prometheus/Grafana 5xx and p99 latency. Set weight back to `0` to abort instantly. (For automated Prometheus-gated ramps with GitOps, pair Argo CD with **Argo Rollouts** `AnalysisTemplate`.)

- **Nginx (`nginx/nginx.conf`):**
```nginx
upstream demo_backend {
  server v1_backend:8000 weight=9; # 90%
  server v2_canary:8000  weight=1; # 10%
}
```
- **Ansible (CLI or Semaphore UI):** run `--limit web1` first, verify metrics, then run against `[web]`.
- **AWS ECS + ALB:** use **AWS CodeDeploy** presets like `ECSCanary10Percent5Minutes` or `ECSLinear10PercentEvery1Minute` wired to CloudWatch alarms that shift weight back to `blue` automatically on error spikes.

---

## Two Things People Forget (Interview Favorites)

- **Deploy ≠ Release (Feature Flags):** Infra deploys v2 binaries to 100% of servers; feature flags turn a feature on for internal users → 5% → 100% without touching Kubernetes or AWS.
- **Database Migrations (Expand-and-Contract):** None of the 4 strategies save you if v2 drops a column that v1 still reads during overlap. Always: **1) add new column (expand) → 2) write to both & backfill → 3) switch reads to v2 → 4) drop old column in a later release (contract).**
- **Missing Readiness Probes:** A Rolling update without `/health` readiness checks sends traffic to booting containers and creates instant 502s.

---

## Which One Should You Pick?

- **Dev / internal tool / breaking window** → **Recreate**
- **Default for almost every API** → **Rolling**
- **Need 1-second rollback & can afford 2x compute briefly** → **Blue-Green**
- **High-traffic service with Prometheus/CloudWatch alerts** → **Canary**

*For the quick mental model behind all four, start with [4 Deployment Strategies in 4 Lines](https://medium.com/@ashdeepupadhyay/4-deployment-strategies-in-4-lines-66e4d2c25ebd).*

*(Publishing note for Medium: remove the `Alternate Titles:` block before publishing.)*

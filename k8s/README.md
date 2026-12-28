# Local Kubernetes Lab (`kind` + Ingress + HPA Autoscaling)

Deploys the exact same `demo-app:latest` image into a local **Kubernetes** cluster (`kind`), replacing Docker Compose + manual `nginx.conf` with a **Deployment**, **Service**, **Ingress**, and **Horizontal Pod Autoscaler (HPA)** that automatically scales Pods from **`2 → 5`** under `wrk` load.

## Architecture

```mermaid
flowchart LR
    C["Browser / wrk"] -->|"localhost:8088"| I["ingress-nginx\n(Ingress resource)"]
    I --> S["Service: demo-app\nClusterIP :80 -> :8000"]
    S --> P1["Pod demo-app-1"]
    S --> P2["Pod demo-app-2"]
    S -.-> P5["Pods 3..5\n(auto-created by HPA)"]
    MS["metrics-server"] -->|"CPU %"| HPA["HPA (2..5 @ 50% CPU)"]
    HPA -.->|"scales replicas"| S
```

## Files

- [`kind-config.yaml`](kind-config.yaml) — single control-plane node mapping host `8088 → 80` with `node-labels: "ingress-ready=true"`.
- [`deployment.yaml`](deployment.yaml) — `Deployment/demo-app` (`replicas: 2`, `imagePullPolicy: IfNotPresent`, readiness & liveness probes hitting `/health:8000`, `requests.cpu: 50m` / `limits.cpu: 200m`).
- [`service.yaml`](service.yaml) — `ClusterIP` Service routing `80 → 8000` across healthy `app: demo-app` Pods (replaces Docker DNS + static `backend1`/`backend2`).
- [`ingress.yaml`](ingress.yaml) — `nginx` Ingress routing `/` → `demo-app:80` (replaces manual `nginx.conf`).
- [`hpa.yaml`](hpa.yaml) — `autoscaling/v2` HPA scaling `2 → 5` Pods at `50%` average CPU utilization.
- [`Makefile`](Makefile) — `cluster-up`, `install-addons`, `deploy`, `status`, `load`, `cluster-down`.

## Quick Commands

```sh
make -C k8s cluster-up       # create kind cluster 'demo-lab'
make -C k8s install-addons   # install ingress-nginx + metrics-server
make -C k8s deploy           # build, kind-load demo-app:latest, apply manifests
make -C k8s status           # inspect pods, svc, ingress, hpa

# Watch HPA live in Terminal 2:
kubectl get hpa -w

# Fire load in Terminal 1:
make -C k8s load             # wrk -t4 -c40 -d60s http://127.0.0.1:8088/fast

# Inspect scaling events & test self-healing:
kubectl describe hpa demo-app | tail -n 10
kubectl delete pod -l app=demo-app --wait=false

# Clean up:
make -C k8s cluster-down
```

## Verified HPA Autoscaling (`2 → 4 → 5 → 2` Full Cycle)

Screenshot: [hpa-autoscale.jpg](./hpa-autoscale.jpg)

```text
cpu: 3%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 2m41s
cpu: 4%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 2m46s
cpu: 7%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 3m16s
cpu: 143%/50%   MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 3m31s
cpu: 354%/50%   MINPODS: 2   MAXPODS: 5   REPLICAS: 4   AGE: 3m46s
cpu: 333%/50%   MINPODS: 2   MAXPODS: 5   REPLICAS: 5   AGE: 4m1s
cpu: 332%/50%   MINPODS: 2   MAXPODS: 5   REPLICAS: 5   AGE: 4m16s
cpu: 243%/50%   MINPODS: 2   MAXPODS: 5   REPLICAS: 5   AGE: 4m31s
cpu: 14%/50%    MINPODS: 2   MAXPODS: 5   REPLICAS: 5   AGE: 4m46s
...
cpu: 3%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 5   AGE: 9m31s
cpu: 4%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 9m46s
cpu: 10%/50%    MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 10m
```

**Why did it wait exactly `5m00s` (`4m46s → 9m46s`) to scale back down?**
- HPA's default **`scaleDown.stabilizationWindowSeconds` is `300s` (5 minutes)** to prevent **flapping/thrashing** (scaling down right before a second traffic burst).
- Scale UP is fast (`0s` window, double every 15s); scale DOWN is cautious (`300s` window). You can tune it in [`hpa.yaml`](hpa.yaml) via `spec.behavior.scaleDown.stabilizationWindowSeconds`.

`wrk -t4 -c40 -d60s http://127.0.0.1:8088/fast` delivered **`112,469` requests in `1.00m` (`1,872.96 req/s`, `42.63ms` avg)**.

**Why did it step `2 → 4 → 5` instead of jumping straight to `5`?**
- HPA calculates `ceil(currentReplicas * (currentCPU / targetCPU))`. At `143%/50%`, desired = `ceil(2 × 2.86) = 6`, capped at `maxReplicas: 5`.
- Kubernetes' default `scaleUp` policy limits growth to **100% (doubling) per 15s**—so `2 → 4` first, then `4 → 5` on the next cycle!

## Real-World `kind` Gotchas We Hit

1. **Low macOS disk space (`2.5Gi` free) flipped Docker Desktop's VM read-only** → `etcd` crashed with `fdatasync failed (errno 5)` and `kube-apiserver` returned `EOF`. Fix: free 10–15 GB on macOS and **restart** Docker Desktop so the VM remounts read-write.
2. **`metrics-server` needs `--kubelet-insecure-tls` in `kind`** (because `kind` uses self-signed kubelet certs).
3. **`kubectl rollout status` > `kubectl wait`** after patching `metrics-server`—`kubectl wait` picked up the old unpatched terminating Pod and timed out even though the new Pod was `1/1 Running`.
4. **`imagePullPolicy: IfNotPresent`** is required in `kind` after `kind load docker-image demo-app:latest` so Kubernetes doesn't try pulling from Docker Hub.
5. **`kubectl get hpa,pods -w` fails** (`you may only specify a single resource type`). Use `kubectl get hpa -w` instead.

## Beyond This Lab: 6 Key Kubernetes Concepts

1. **Readiness vs. Liveness Probe:**
   - **Readiness** (`/health`): *"Should the Service route traffic to this Pod?"* Failure **removes the Pod from Service endpoints** (no restart).
   - **Liveness** (`/health`): *"Is this Pod stuck/dead?"* Failure **restarts** the container.
   - Avoid checking a shared DB inside `livenessProbe`—a brief DB blip will restart all Pods at once.
   - Deep dive: [Liveness and Readiness Probe (Medium)](https://medium.com/@ashdeepupadhyay/liveness-and-readiness-probe-f7780b34acc7).
2. **Requests vs. Limits** ([`deployment.yaml`](deployment.yaml)):
   - `requests` (`50m` CPU, `64Mi` RAM) — reserved for scheduling **and** used as the denominator for HPA CPU %.
   - `limits` (`200m` CPU, `128Mi` RAM) — exceed CPU → **throttled**; exceed memory → **`OOMKilled`**.
3. **HPA + Cluster Autoscaler / Karpenter:** HPA scales **Pods**; Karpenter / Cluster Autoscaler scales **nodes** when Pods sit in `Pending` due to full nodes. Production EKS uses both.
4. **Rolling Updates & Graceful Shutdown:** new Pods pass `readinessProbe` before old Pods terminate (`maxSurge` / `maxUnavailable`). Combine with `preStop` sleep / `SIGTERM` handling to drain in-flight requests.
5. **ConfigMap vs. Secret:** keep config out of the image (`ConfigMap` for non-sensitive values, `Secret`—usually synced from AWS Secrets Manager via External Secrets Operator—for credentials).
6. **Namespaces & `PodDisruptionBudget` (PDB):** Namespaces isolate apps/teams; PDB (e.g., `minAvailable: 1`) prevents node drains from taking down all Pods at once.

## Mapping: Docker Compose → Kubernetes → AWS EKS

| Day 1–2 (Docker Compose) | Day 3 (Local Kubernetes / `kind`) | Production (AWS EKS) |
|---|---|---|
| `demo-app:latest` (local image) | `kind load docker-image` | **Amazon ECR** (tag with git SHA) |
| `backend1`, `backend2` containers | **Deployment** (`replicas: 2` Pods) | **EKS Deployment** across worker nodes / Fargate |
| Docker DNS (`backend1`, `backend2`) | **Service** (`ClusterIP` + kube-dns) | **K8s Service** (backed by VPC CNI / Endpoints) |
| Manual `nginx.conf` on `:8080` / `:8443` | **Ingress** (`ingress-nginx` on `:8088`) | **AWS Load Balancer Controller** (ALB) or Ingress Nginx |
| Manual `--scale backend=5` | **HPA** (`2 → 5` @ 50% CPU) | **HPA** + **Karpenter / Cluster Autoscaler** |
| Sidecar `nginx-exporter` in Compose | Sidecar container in the same Pod | Sidecar container in the same Pod + AMP/AMG |

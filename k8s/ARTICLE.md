# From Docker Compose to Local Kubernetes: Watching Pods Autoscale Live (`2 → 4 → 5`)

**Alternate Titles:**
- *Kubernetes From First Principles: Deploying One Python Image With `kind`, Ingress, and HPA Autoscaling*
- *Docker Compose vs. Kubernetes: Watching My `demo-app` Scale Automatically Under `wrk` Load*

*Subtitle: Taking the exact same zero-dependency Python container from Day 1, deploying it into a local `kind` cluster, and watching HPA double replicas live.*

---

Across the last few labs, I took one tiny zero-dependency Python app (`demo-app:latest`) through Docker, Compose + Nginx, failover tuning, rate limiting, caching, local HTTPS, HTTP/1.1 keep-alive, Prometheus, and Grafana.

The last big piece of the mental model: **true autoscaling**.

Docker Compose only lets you scale **manually** (`--scale backend=5`). To watch containers automatically scale up when CPU spikes—just like **AWS EKS** in production—I moved the exact same `demo-app:latest` image into a local **Kubernetes** cluster using **`kind`**.

---

## 1. How Compose Maps Straight to Kubernetes

Every concept I already learned carried over 1-to-1:

- `backend1` / `backend2` containers → **Deployment** (`replicas: 2` **Pods**)
- Docker DNS (`backend1`, `backend2`) → **Service** (`ClusterIP`, built-in DNS + load balancing)
- Manual `nginx.conf` on `:8080` → **Ingress** (`ingress-nginx` controller on `:8088`)
- Manual `--scale backend=5` → **HPA** (automatically scales `2 → 5` Pods at `50%` CPU)

---

## 2. The 4 Manifests (Nothing Extra)

- **`deployment.yaml`**: runs `demo-app:latest` with `replicas: 2`, `imagePullPolicy: IfNotPresent` (so `kind` uses the locally loaded image), readiness & liveness probes hitting `/health:8000` (see my deep dive: [Liveness and Readiness Probe](https://medium.com/@ashdeepupadhyay/liveness-and-readiness-probe-f7780b34acc7)), and CPU `requests: 50m` / `limits: 200m` (**required** for HPA to compute CPU %!).
- **`service.yaml`**: `ClusterIP` Service routing port `80` → `targetPort: 8000` across every healthy Pod matching `app: demo-app`.
- **`ingress.yaml`**: `ingressClassName: nginx` routing `/` → Service `demo-app:80`.
- **`hpa.yaml`**: `autoscaling/v2` HorizontalPodAutoscaler targeting `Deployment/demo-app`, `minReplicas: 2`, `maxReplicas: 5`, target `50%` average CPU.

To make `kind` behave like a real cluster, the `Makefile` installs two add-ons:
1. **`ingress-nginx`** (so Ingress routes traffic from `http://127.0.0.1:8088` into the cluster).
2. **`metrics-server`** (patched with `--kubelet-insecure-tls` because `kind` uses self-signed kubelet certs—without it, HPA stays stuck at `cpu: <unknown>/50%` forever!).

---

## 3. Verifying Load Balancing Through Ingress

After `make -C k8s cluster-up && make -C k8s install-addons && make -C k8s deploy`, both Pods came up `1/1 Running`, `metrics-server` reported live CPU/memory, and hitting `http://127.0.0.1:8088/fast` rotated right across the Pod names:

```json
{"endpoint": "fast", "host": "demo-app-75556f7749-j89bh"}
{"endpoint": "fast", "host": "demo-app-75556f7749-nqrfw"}
{"endpoint": "fast", "host": "demo-app-75556f7749-j89bh"}
{"endpoint": "fast", "host": "demo-app-75556f7749-nqrfw"}
```

Zero hardcoded `backend1` / `backend2` names anywhere.

---

## 4. Watching HPA Autoscale Live (`2 → 4 → 5 → 2` Full Cycle)

I opened two terminals side by side:
- **Left:** `kubectl get hpa -w`
- **Right:** `make -C k8s load` (`wrk -t4 -c40 -d60s http://127.0.0.1:8088/fast`)

Here's the exact scaling progression captured live:

![Side-by-side terminal showing kubectl get hpa -w autoscaling demo-app from 2 to 4 to 5 and back down to 2 exactly 5 minutes after CPU dropped](./hpa-autoscale.jpg)

```text
cpu: 3%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 2m41s
cpu: 7%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 3m16s
cpu: 143%/50%   MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 3m31s
cpu: 354%/50%   MINPODS: 2   MAXPODS: 5   REPLICAS: 4   AGE: 3m46s
cpu: 333%/50%   MINPODS: 2   MAXPODS: 5   REPLICAS: 5   AGE: 4m1s
cpu: 14%/50%    MINPODS: 2   MAXPODS: 5   REPLICAS: 5   AGE: 4m46s
...
cpu: 3%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 5   AGE: 9m31s
cpu: 4%/50%     MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 9m46s
cpu: 10%/50%    MINPODS: 2   MAXPODS: 5   REPLICAS: 2   AGE: 10m
```

### Why it stepped `2 → 4 → 5`, then waited **exactly 5 minutes** to return to `2`
- **Scale UP (`2 → 4 → 5`):** HPA computes `ceil(currentReplicas × currentCPU / targetCPU)` (`ceil(2 × 143/50) = 6`, clamped to `maxReplicas: 5`). Kubernetes' default `scaleUp` policy doubles replicas every 15s—so `2 → 4` first, then `4 → 5`.
- **Scale DOWN (`5 → 2` at `9m46s`):** CPU dropped below 50% at **`4m46s`**, and HPA waited **exactly `300s` (5m00s)** before scaling back down at **`9m46s`**! That's `scaleDown.stabilizationWindowSeconds: 300`, preventing Pods from flapping during brief dips between traffic bursts.

And `wrk` pushed **`112,469` requests in `1.00m`** (`1,872.96 req/s`, `42.63ms` average).

---

## 5. Three Real-World `kind` Gotchas Worth Sharing

1. **Low host disk space kills `etcd`:** when my Mac dropped to `2.5Gi` free, Docker Desktop's Linux VM hit `fdatasync failed (errno 5)` and flipped **read-only**, crashing `etcd` inside `kind`. Freeing space to ~10 GB and **restarting** Docker Desktop fixed it completely.
2. **`kubectl rollout status` beats `kubectl wait` after patching:** after patching `metrics-server`, `kubectl wait` timed out on the *old terminating Pod* even though the new Pod was already `1/1 Running`.
3. **`kubectl get hpa,pods -w` isn't allowed:** `-w` only accepts one resource type—use `kubectl get hpa -w`.

---

## 6. How This Maps to AWS EKS

- Local `kind` cluster → **Amazon EKS** managed control plane
- `kind load docker-image demo-app:latest` → push `demo-app:<git-sha>` to **Amazon ECR**
- `Deployment` + `Service` → **EKS Deployment + Service** across EC2/Fargate nodes
- `ingress-nginx` (`:8088`) → **AWS Load Balancer Controller** (provisions an ALB automatically)
- **HPA (`2 → 5`)** → **EKS HPA** (scales Pods) + **Karpenter / Cluster Autoscaler** (scales nodes when Pods run out of CPU/RAM)

*(Publishing note for Medium: Medium renders these bullets cleanly—just delete the `Alternate Titles:` block before publishing.)*

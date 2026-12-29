# Argo CD GitOps on Local `kind`: Watching Kubernetes Self-Heal in 5 Seconds

**Alternate Titles:**
- *Argo CD From First Principles: `Synced` vs. `Healthy`, Live Drift Healing, and the Visual Resource Tree*
- *Git as the Single Source of Truth: Deploying `demo-app` Automatically With Argo CD*

*Subtitle: Replacing manual `kubectl apply` with a pull-based GitOps loop—and watching Argo CD recreate a deleted Service in 5 seconds flat.*

---

In earlier labs, I built a Python container, wired Nginx + Prometheus + Grafana + Jaeger, deployed `demo-app` to local Kubernetes (`kind`), added GitHub Actions CI + Trivy scanning, and wrote Terraform for both Docker and AWS.

One piece was still manual: **getting changes from Git into Kubernetes.**

That's what **Argo CD (GitOps)** solves:
- **Git** stores the desired state (your `k8s/` folder).
- **Argo CD** runs *inside* Kubernetes, watches Git continuously, and keeps the cluster matching Git automatically—with **no cluster admin credentials stored in GitHub Actions**.

---

## 1. Argo CD Basics & Architecture (What Actually Runs Inside K8s)

Argo CD isn't just a UI—it's a small set of components running inside your cluster (`argocd` namespace):

```text
Dev merges PR ──▶ GitHub Actions (CI) ──▶ pushes image to ECR + updates tag in Git
                                                      │
                                                      ▼
                                            Git Repo (main -> k8s/)
                                                      │ polls ~3m / webhook
                                                      ▼
┌────────────────────────────── Argo CD (inside K8s / EKS) ─────────────────────────┐
│  argocd-repo-server     ── clones Git & renders YAML / Helm / Kustomize           │
│         │                                                                         │
│         ▼                                                                         │
│  argocd-application-controller ── diffs Git vs live cluster; syncs & self-heals   │
│         ▲               ▲                                                         │
│         │               └── argocd-redis (caches repo & cluster state)            │
│  argocd-server (Web UI / API) ── argocd-dex-server (SSO: GitHub / Google / Okta)  │
└───────────────────────────────────────┬───────────────────────────────────────────┘
                                        ▼
                K8s API Server (Deployment / Service / Ingress / HPA)
```

- **Why not just run `kubectl apply` in GitHub Actions?**
  1. **Zero manual deploys** once installed (Argo CD setup is one-time; day-to-day is just `git push`).
  2. **Self-healing drift** (manual edits/deletes are automatically reverted).
  3. **Stronger security** (GitHub Actions never holds cluster admin credentials).
  4. **Instant rollbacks & visibility** (`git revert` rolls back production, plus a live resource health tree).

*(On **AWS EKS**, this is the exact same loop—Terraform creates the VPC/ECR/ALB/EKS cluster once, CI builds & pushes SHA-tagged images to ECR, and Argo CD pulls and rolls them out automatically.)*

### Pros & Cons: Earlier Push CD vs. Argo CD GitOps

**Earlier approach (manual / `kubectl apply` from CI):**
- **Pros:** super simple to start, zero extra controllers eating cluster RAM/CPU, easy to run quick emergency commands or inject CI secrets directly.
- **Cons:** CI must hold cluster admin credentials for every environment, manual drift (`kubectl edit/delete`) stays broken silently until the next deploy, no visual health tree, and rollbacks depend on CI logs.

**Argo CD (Pull CD / GitOps):**
- **Pros:** CI never needs cluster credentials, automatic drift detection & self-healing (`svc` restored in 5s!), Git history becomes your audit log (`git revert` = rollback), and a live resource dependency tree separating `Synced` vs. `Healthy`.
- **Cons:** extra moving parts to run and upgrade inside Kubernetes (controller, repo-server, server, Redis, Dex), secrets can't live in plain Git (you need External Secrets / Sealed Secrets), and `selfHeal: true` will overwrite a panic `kubectl` hotfix unless you pause auto-sync or commit the fix to Git.

**Rule of thumb:** solo project or tiny single cluster → Push CD is fine. Production team, multiple EKS clusters, or compliance requirements → Argo CD wins easily.

---

## 2. One Tiny `Application` Manifest

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: demo-app
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/ashdeepupadhyay/backend-infra.git
    targetRevision: main
    path: k8s
    directory:
      exclude: "kind-config.yaml"
  destination:
    server: https://kubernetes.default.svc
    namespace: default
  syncPolicy:
    automated:
      prune: true      # delete resources removed from Git
      selfHeal: true   # revert manual kubectl drift automatically
```

Two details that immediately saved time:
- **`exclude: "kind-config.yaml"`** — `k8s/kind-config.yaml` is a `kind` CLI file, not a Kubernetes manifest.
- **`kubectl apply --server-side --force-conflicts`** — Argo CD's `applicationsets.argoproj.io` CRD is larger than Kubernetes' 256 KB client-side annotation limit, so plain `kubectl apply` fails on install.

---

## 3. The #1 Argo CD Lesson: `Synced` vs. `Healthy`

Right after installing Argo CD and syncing `k8s/`, the UI showed something super educational: **`Degraded` + `Synced`**:

![Argo CD UI showing demo-app as Synced but Degraded before metrics-server was installed](./argocd-degraded-before.jpg)

Those two badges mean completely different things:
- **`Synced` (green checkmark):** the live cluster **matches** your Git repo.
- **`Healthy` / `Degraded` (heart):** are the running resources actually healthy right now?

Mine was `Degraded` because the fresh `kind` cluster didn't have `metrics-server` yet, so the HPA couldn't read CPU metrics (`cpu: <unknown>/50%`). Installing `metrics-server` immediately fixed the HPA!

---

## 4. Watching Self-Healing Drift in 5 Seconds

With `selfHeal: true`, I ran one destructive command on purpose:

```sh
kubectl delete service demo-app && sleep 5 && kubectl get service demo-app
```

![Terminal showing service demo-app deleted and automatically recreated by Argo CD 5 seconds later](./argocd-self-heal-terminal.jpg)

**5 seconds later**, `service/demo-app` was right back (`10.96.53.226`, `AGE: 5s`)—without anyone running `kubectl apply`.

---

## 5. The Live Resource Dependency Tree

Clicking the `demo-app` card in Argo CD shows the entire Kubernetes graph in real time:

![Argo CD resource dependency tree showing svc, deploy, rs, 2 running pods, and hpa healthy with ingress progressing](./argocd-app-tree.jpg)

- **`svc/demo-app`** — green heart + green check (`5 minutes` old—the exact Service Argo CD self-healed!).
- **`deploy/demo-app` → `rs/demo-app-75556f7749` → 2 `Pods` (`1/1 running`)** — all green.
- **`hpa/demo-app`** — green heart + green check after installing `metrics-server`.
- **`ing/demo-app`** — **`Progressing`** (Argo CD literally tells you on the top left: `Caused by networking.k8s.io/Ingress:default/demo-app` because `ingress-nginx` wasn't installed in this cluster!).

That instant root-cause visibility is why teams love Argo CD in production.

---

## 6. How the Full Triad Fits Together

- **Terraform** → provisions infrastructure (VPC, ECR, ALB, EKS/ECS).
- **Argo CD** → continuously syncs Kubernetes manifests from Git (GitOps).
- **GitHub Actions (CI)** → tests, validates, builds `demo-app:<git-sha>`, scans with Trivy, pushes to ECR, and updates the tag in Git.
- **Ansible (+ AWX)** → configures OS/servers where containers don't live (next lab!).

*(Publishing note for Medium: crop the Chrome tab bar from the two browser screenshots before uploading, and delete the `Alternate Titles:` block before publishing.)*

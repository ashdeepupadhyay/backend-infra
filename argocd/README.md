# Argo CD GitOps Lab (`argocd/`)

Installs **Argo CD** inside the local `kind` cluster (`demo-lab`) and points it straight at this repo's `k8s/` folder on `main`—demonstrating **Pull CD (GitOps)**, **`Synced` vs. `Healthy`**, and **automatic self-healing drift** (`selfHeal: true`).

## How GitOps Works Here

```mermaid
flowchart LR
    G["GitHub Repo\n(main -> k8s/)"] <-->|"polls & diffs"| A["Argo CD\n(inside kind)"]
    A -->|"auto-sync & selfHeal"| K["Kubernetes\nDeployment / Service / Ingress / HPA"]
    D["Manual: kubectl delete svc"] -.->|"drift detected in <5s"| A
```

- **Git** stores the desired state (`k8s/`).
- **Argo CD** runs *inside* Kubernetes, continuously comparing Git vs. live cluster state and reconciling differences automatically (no cluster credentials needed in GitHub Actions!).

## Argo CD Basics & Internal Architecture

```mermaid
flowchart TB
    DEV["Dev merges PR to main"] --> CI["GitHub Actions (CI)\nbuild SHA + Trivy + push ECR\n+ bump tag in k8s/"]
    CI --> GIT["Git Repo (Source of Truth)\nmain -> k8s/"]

    subgraph ARGOCD["Argo CD (inside Kubernetes / EKS)"]
        UI["argocd-server\n(Web UI & API :8089)"]
        DEX["argocd-dex-server\n(SSO / OIDC)"]
        REPO["argocd-repo-server\n(clones Git, renders YAML)"]
        REDIS["argocd-redis\n(state cache)"]
        CTRL["argocd-application-controller\n(reconcile & selfHeal loop)"]
    end

    GIT -->|"polls ~3m / webhook"| REPO
    REPO --> CTRL
    REPO <--> REDIS
    CTRL <--> REDIS
    UI <--> CTRL
    UI <--> DEX
    CTRL -->|"syncs desired state\n(reverts drift)"| K8S["K8s API Server\nDeployment / Service / Ingress / HPA"]
```

- **`argocd-server`:** Web UI, CLI, and API server (plus RBAC).
- **`argocd-repo-server`:** clones your Git repo and renders manifests (plain YAML, Helm, or Kustomize).
- **`argocd-application-controller`:** the brain—continuously diffs Git vs. live Kubernetes state, marks `Synced` / `OutOfSync`, and triggers `selfHeal`.
- **`argocd-redis`:** lightweight cache keeping repo/cluster diffs fast.
- **`argocd-dex-server`:** bridges SSO providers (GitHub, Google, Okta) for production auth.

Why use Argo CD instead of just `kubectl apply` in CI?
1. No manual deploys (merge to `main` → auto-rollout).
2. Automatic **self-healing drift** (`kubectl delete svc` snapped back in 5s).
3. Better security (**no cluster admin credentials in GitHub Actions**).
4. Audit log + instant rollbacks via `git revert` + visual health tree.

## Pros & Cons: Push CD (Earlier) vs. Argo CD GitOps

| Dimension | Push CD (`kubectl apply` in CI / manual) | Pull CD / GitOps (Argo CD) |
|---|---|---|
| **Setup complexity** | **Pro:** very simple, zero extra controllers running in cluster | **Con:** extra components to run, monitor, upgrade, and secure inside K8s |
| **Resource footprint** | **Pro:** zero idle RAM/CPU overhead | **Con:** consumes cluster memory/CPU (controller, repo-server, server, redis, dex) |
| **Cluster credentials** | **Con:** CI system must hold kubeconfig / admin tokens to reach every cluster | **Pro:** cluster pulls from Git; CI never needs cluster admin creds |
| **Drift detection & healing** | **Con:** manual `kubectl edit/delete` silently stays broken until next deploy | **Pro:** continuous reconcile loop catches & reverts drift in seconds |
| **Rollback & audit trail** | **Con:** tied to CI run history; manual hotfixes bypass logs | **Pro:** Git history *is* the deploy log; `git revert` rolls back cleanly |
| **Visibility** | **Con:** CLI logs only (`kubectl get ...`) | **Pro:** live UI dependency tree + clear `Synced` vs `Healthy` status |
| **Secrets & emergency fixes** | **Pro:** straightforward to pass CI secrets or run a quick emergency command | **Con:** secrets need External Secrets / Sealed Secrets; `selfHeal` reverts hasty `kubectl` hotfixes unless committed to Git (or auto-sync paused!) |
| **Best fit** | Tiny apps, solo devs, 1 local/small cluster | Production teams, multi-cluster EKS, strict security/compliance |

## Files

- [`application.yaml`](application.yaml) — Argo CD `Application` pointing to `https://github.com/ashdeepupadhyay/backend-infra.git` (`targetRevision: main`, `path: k8s`, `exclude: "kind-config.yaml"`), with `automated: { prune: true, selfHeal: true }`.
- [`Makefile`](Makefile) — `cluster-up`, `install-argocd` (uses `--server-side --force-conflicts`), `apply-app`, `password`, `ui` (`https://localhost:8089`), `status`, `drift-test`, `cluster-down`.

## Quick Commands

```sh
make -C argocd cluster-up        # create kind cluster + load demo-app:latest
make -C argocd install-argocd    # install Argo CD (--server-side)
make -C argocd apply-app         # apply Application pointing at GitHub main/k8s

# UI access (user: admin)
make -C argocd password
make -C argocd ui                # https://localhost:8089

# Live self-healing drift test
make -C argocd drift-test        # deletes svc/demo-app -> recreated in ~5s!

# Clean up
make -C argocd cluster-down
```

## One-Time Setup vs. Day-to-Day (How to Run & Close)

- **One-time setup:** install Argo CD (`install-argocd`) and apply `application.yaml` (`apply-app`). You do **not** run these on every commit.
- **Day-to-day after setup:** just commit & push edits to `k8s/` (or let CI bump the image tag in Git)—Argo CD polls every ~3 minutes (or immediately via webhook) and rolls changes out automatically.
- **Admin password:** auto-generated on every new install inside `argocd-initial-admin-secret`—retrieve anytime with `make -C argocd password` (never commit it). In production, delete that secret and connect SSO (GitHub/Google/Okta via OIDC).

### Start / Open UI / Stop

```sh
# Start cluster + Argo CD + app (only needed if cluster was deleted)
make -C argocd cluster-up
make -C argocd install-argocd
make -C argocd apply-app

# Optional: check password & open UI (https://localhost:8089, user: admin)
make -C argocd password
make -C argocd ui          # press Ctrl+C in this terminal to stop only the port-forward

# Test self-healing drift
make -C argocd drift-test

# Close / delete the entire local kind cluster (frees RAM & disk)
make -C argocd cluster-down
```

## Key Learnings & Gotchas

1. **`Synced` vs. `Healthy` (most important Argo CD distinction):**
   - `Synced` = cluster matches Git.
   - `Healthy` / `Degraded` / `Progressing` = are the live Kubernetes resources actually working?
   - Initial state showed `Synced` + **`Degraded`** because `metrics-server` wasn't installed yet (`hpa` reported `cpu: <unknown>/50%`). Installing `metrics-server` turned `hpa` **Healthy** immediately!
   - `ing/demo-app` showed **`Progressing`** (not a bug!) simply because `ingress-nginx` wasn't installed on this cluster (`Caused by networking.k8s.io/Ingress:default/demo-app`).
2. **Self-healing drift (`selfHeal: true`):**
   - Deleting `service/demo-app` manually (`kubectl delete service demo-app`) caused Argo CD to detect drift and recreate it from Git in **5 seconds** (`10.96.53.226`, `AGE: 5s`).
3. **`kubectl apply --server-side --force-conflicts`:**
   - Required when installing Argo CD because the `applicationsets.argoproj.io` CRD exceeds Kubernetes' 256 KB client-side `last-applied-configuration` annotation limit.
4. **Exclude non-K8s YAML in `path: k8s`:**
   - `directory.exclude: "kind-config.yaml"` prevents Argo CD from failing on the `kind` CLI cluster config file.

## Screenshots

- [argocd-degraded-before.jpg](./argocd-degraded-before.jpg) — `Synced` + `Degraded` before installing `metrics-server`.
- [argocd-self-heal-terminal.jpg](./argocd-self-heal-terminal.jpg) — `kubectl delete service demo-app` auto-healed in 5s (`10.96.53.226`).
- [argocd-app-tree.jpg](./argocd-app-tree.jpg) — live dependency tree (`svc`, `deploy`, `rs`, 2 `pods`, and `hpa` green; `ing` clearly flagged as `Progressing`).

## AWS / Production Mapping

- Argo CD on `kind` → **Argo CD on Amazon EKS** (or EKS Auto Sync / Flux CD).
- Combined with GitHub Actions CI: CI builds & scans `demo-app:<git-sha>`, pushes to **ECR**, updates the image tag in Git, and **Argo CD** pulls and rolls it out automatically.

# CI/CD & Container Security (GitHub Actions + Trivy)

Automates verification of every lab in this repo on every push to `main`, every Pull Request, and manual `workflow_dispatch` via [`.github/workflows/ci.yml`](../.github/workflows/ci.yml).

## Pipeline (4 Parallel Jobs)

| Job | What it checks | Runtime (PR #1) |
|---|---|---|
| `Unit Tests (demo-app)` | Python `3.12` runs `unittest` suite (`demo-app/test_server.py`) | `5s` |
| `Validate Docker Compose` | `docker compose config -q` on root and `tracing/docker-compose.yml` | `6s` |
| `Validate Kubernetes Manifests` | `kubeconform -strict -summary` on `deployment`, `service`, `ingress`, `hpa` | `5s` |
| `Build & Trivy Security Scan` | Builds `demo-app:<git-sha>` and scans for fixable `HIGH,CRITICAL` CVEs | `30s` |

Uses least-privilege `permissions: contents: read`. Trivy starts in report-only mode (`exit-code: "0"`); flip to `"1"` to fail PRs on fixable `HIGH,CRITICAL` vulnerabilities.

## Real-World Supply Chain Catch (`trivy-action@0.28.0` → `v0.36.0`)

- First PR run (`803972f`): **3/4 passed**; `Build & Trivy Security Scan` failed in `2s` with `Unable to resolve action aquasecurity/trivy-action@0.28.0`.
- Why: Aqua Security retired non-`v`-prefixed tags (`0.0.1`–`0.34.2`) after a tag-manipulation supply-chain incident and migrated valid releases to strict **`v`-prefixed tags** (e.g., `v0.36.0`).
- Fix (`76d5a06`): updated to `aquasecurity/trivy-action@v0.36.0` → **4/4 green**!
- Extra production hardening tip: pin third-party Actions to a **full commit SHA** (not just a mutable tag) for maximum supply-chain safety.

## Push CD vs. GitOps (Argo CD)

```text
Push CD:   GitHub Actions ──(kubectl apply)──▶ Kubernetes
GitOps:    GitHub Actions ──(update tag in Git)──▶ Git Repo ◀──(polls & syncs)── Argo CD (in K8s)
```

- **GitHub Actions (CI):** tests, validates YAML, builds `demo-app:<git-sha>`, scans with Trivy, pushes image to a registry (e.g., Amazon ECR).
- **Argo CD (CD / GitOps — optional):** runs *inside* Kubernetes, watches `k8s/`, auto-syncs cluster state, detects/heals manual drift, and enables one-click `git revert` rollbacks without storing cluster credentials in GitHub. (Main alternative: **Flux CD**.)

## Screenshots (PR #1)

- [pr-failed-trivy-tag.jpg](./pr-failed-trivy-tag.jpg) — PR #1 initial run (`803972f`, 3/4 passing).
- [trivy-action-error.jpg](./trivy-action-error.jpg) — exact `unable to find version 0.28.0` error.
- [pr-all-checks-green.jpg](./pr-all-checks-green.jpg) — PR #1 after `fix(ci): update trivy-action to v0.36.0` (`76d5a06`, **4/4 green**).

## AWS Mapping

| Local / GitHub CI | AWS equivalent |
|---|---|
| GitHub Actions CI | **AWS CodeBuild / CodePipeline** (or keep GitHub Actions with OIDC!) |
| Trivy image scan | **Amazon Inspector** / ECR Enhanced Scanning |
| `demo-app:${{ github.sha }}` | Immutable image tag pushed to **Amazon ECR** |
| Argo CD (GitOps) | **Argo CD on EKS** (or EKS Auto Sync / Flux CD) |

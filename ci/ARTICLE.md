# Adding GitHub Actions CI + Trivy Security Scanning (and Catching a Real Supply-Chain Tag Change on PR #1)

**Alternate Titles:**
- *From Local Labs to Automated Checks: 4 Parallel GitHub Actions Jobs in 30 Seconds*
- *Why My First Trivy Action Failed on PR #1—and What It Taught Me About CI Supply-Chain Security*

*Subtitle: Tying every Docker, Compose, Nginx, Kubernetes, and Tracing lab together with automated tests, `kubeconform`, SHA-tagged builds, and Trivy scanning.*

---

Across the last few labs, I built a Python backend, Compose + Nginx stack, failover tuning, rate limiting, caching, TLS 1.3, HTTP/1.1 keep-alive, Prometheus + Grafana, Kubernetes + HPA, and OpenTelemetry + Jaeger.

Until now, verifying them meant running commands **by hand**.

So I added a single GitHub Actions workflow (`.github/workflows/ci.yml`) on a feature branch (`ci/github-actions`), opened **PR #1**, and let GitHub check everything automatically.

---

## 1. The 4 Parallel Jobs

Every push to `main` and every Pull Request now runs 4 jobs in parallel with least-privilege `permissions: contents: read`:

1. **`Unit Tests (demo-app)`** — Python `3.12` runs `demo-app/test_server.py`.
2. **`Validate Docker Compose`** — runs `docker compose config -q` on both `docker-compose.yml` and `tracing/docker-compose.yml`.
3. **`Validate Kubernetes Manifests`** — installs pinned `kubeconform` (`v0.6.7`) and validates `deployment.yaml`, `service.yaml`, `ingress.yaml`, and `hpa.yaml` with `-strict -summary`.
4. **`Build & Trivy Security Scan`** — builds `demo-app:${{ github.sha }}` (immutable SHA tag—never just `:latest`) and scans it for fixable `HIGH,CRITICAL` vulnerabilities with **Trivy**.

*(I kept Trivy at `exit-code: "0"` for visibility first; flipping it to `"1"` turns it into a hard merge gate.)*

---

## 2. PR #1 First Run: 3 Green, 1 Real-World Surprise

As soon as I opened PR #1 (`803972f`), three of the four jobs passed in **5–7 seconds**—and the Trivy job failed in **2 seconds**:

![GitHub PR #1 initial run showing 3 green checks and Build & Trivy Security Scan failing after 2s](./pr-failed-trivy-tag.jpg)

Clicking into the job showed the exact error:

![GitHub Actions error log showing Unable to resolve action aquasecurity/trivy-action@0.28.0](./trivy-action-error.jpg)

```text
Error: Unable to resolve action `aquasecurity/trivy-action@0.28.0`, unable to find version `0.28.0`
```

Why? After a real-world **tag-manipulation supply-chain incident**, Aqua Security retired older non-`v`-prefixed tags (`0.0.1`–`0.34.2`) and migrated valid releases to strict **`v`-prefixed tags** (like `v0.36.0`).

It was a great reminder that CI workflows depend on third-party code too—and why security-conscious teams pin critical Actions to **full commit SHAs** instead of relying solely on tags.

---

## 3. One-Line Fix → 4/4 Green in 30 Seconds

Updating the tag to `aquasecurity/trivy-action@v0.36.0` and pushing `76d5a06` to the PR branch turned everything green:

![GitHub PR #1 after updating trivy-action to v0.36.0 showing all 4 successful checks](./pr-all-checks-green.jpg)

- `Build & Trivy Security Scan` — **30s**
- `Unit Tests (demo-app)` — **5s**
- `Validate Docker Compose` — **6s**
- `Validate Kubernetes Manifests` — **5s**

Total wall-clock time on the PR: **30 seconds** because all 4 jobs run in parallel.

---

## 4. Do You Need Argo CD Too? (Push CD vs. GitOps)

A question I asked right after setting this up: *does Kubernetes require Argo CD?*

**No—it's optional**, and the distinction is super clean:

- **GitHub Actions (CI):** tests, validates YAML, builds `demo-app:<git-sha>`, scans with Trivy, and pushes to a registry (like **Amazon ECR**).
- **Push CD (simpler):** GitHub Actions runs `kubectl apply` or `helm upgrade` directly. Great for small setups, *but* GitHub has to hold cluster credentials.
- **Pull CD / GitOps (Argo CD):** Argo CD runs **inside** Kubernetes, watches `k8s/` in Git, and automatically syncs whenever Git changes—no cluster credentials in GitHub, automatic drift healing, and rollbacks via `git revert`.

```text
Push CD:  GitHub Actions ──(kubectl apply)──▶ Kubernetes
GitOps:   GitHub Actions ──(update tag in Git)──▶ Git Repo ◀──(polls & syncs)── Argo CD
```

---

## 5. How This Maps to AWS

- **GitHub Actions CI** → AWS CodeBuild / CodePipeline *(or keep GitHub Actions using OIDC so you never store static AWS keys in secrets!)*
- **Trivy scan** → **Amazon Inspector** / ECR Enhanced Scanning
- **`demo-app:${{ github.sha }}`** → immutable image tag in **Amazon ECR**
- **Argo CD** → **Argo CD on EKS** (or Flux CD)

*(Publishing note for Medium: crop the top Chrome tab bar from the 3 GitHub screenshots before uploading, and delete the `Alternate Titles:` block before publishing.)*

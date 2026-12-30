# Running Ansible From a Web UI on a MacBook Air: Semaphore UI vs. AWX

**Alternate Titles:**
- *Skipping the 6 GB Kubernetes Overhead: Running Ansible Playbooks Live in Semaphore UI*
- *Semaphore UI vs. AWX (Open-Source Ansible Tower): Architecture, DAG Workflows, and a Working Local Setup*

*Subtitle: Turning the exact same `ansible/playbook.yml` into a one-click browser job with encrypted credentials, live logs, and SQLite—in ~50 MB.*

---

After running Ansible from the CLI over real SSH, the next natural question was: **how do teams run playbooks without everyone SSHing from their laptops?**

There are two popular open-source answers:
- **AWX** (upstream of **Red Hat Ansible Automation Platform / Tower**) — full enterprise powerhouse on Kubernetes (~4–6 GB RAM + Postgres + Redis + multiple pods), with **free built-in visual DAG Workflow Job Templates**.
- **Semaphore UI** — lightweight single container (**~50 MB** with SQLite) that supports **Ansible, Terraform, OpenTofu, Terragrunt, and Bash** out of the box.

On a MacBook Air, Semaphore UI was the clear choice for running live—while knowing AWX's architecture for enterprise and interviews.

---

## 1. One Gotcha Before Starting: BoltDB Was Removed in v2.19+

Many online Compose tutorials still show `SEMAPHORE_DB_DIALECT=bolt`. In Semaphore `v2.19+` (I pulled **`v2.20.26`**), BoltDB was completely removed.

Switching one line to **`SEMAPHORE_DB_DIALECT=sqlite`** runs cleanly with zero extra database container:

```yaml
semaphore:
  image: semaphoreui/semaphore:latest
  ports:
    - "3001:3000"
  environment:
    - SEMAPHORE_DB_DIALECT=sqlite
    - SEMAPHORE_ADMIN=admin
    - SEMAPHORE_ADMIN_PASSWORD=admin
    - SEMAPHORE_ADMIN_NAME=Admin
    - SEMAPHORE_ADMIN_EMAIL=admin@localhost
    - SEMAPHORE_ACCESS_KEY_ENCRYPTION=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
  volumes:
    - semaphore_data:/var/lib/semaphore
    - ./:/workspace:ro
```

*(Note: that all-zero base64 key and `admin`/`admin` login are strictly for local labs—generate a random 32-byte base64 key and strong credentials in production!)*

I also added **`ansible/inventory-docker.ini`** pointing at `web1:22` and `web2:22` over Docker DNS with `app_env=semaphore-ui`—so hitting `/health` immediately proves the UI configured the servers.

---

## 2. Wiring Up Semaphore UI (60 Seconds)

Inside `http://localhost:3001` (`demo-infra` project):
1. **Key Store** → `local-ssh-key` (`SSH Key`, user `root`, private key from `ansible/.ssh/id_ed25519`).
2. **Repositories** → `local-ansible`, path `/workspace` (auto-detected as **`abs. path`**), Access Key `None`.
3. **Inventory** → `docker-web`, type `File`, path `inventory-docker.ini`, repo `local-ansible`, creds `local-ssh-key`.
4. **Task Templates** → **`Ansible Playbook`**, notice how Semaphore supports multiple tools in one dropdown:

![Semaphore UI New Template dropdown showing Ansible Playbook, Terraform Code, Terragrunt Code, OpenTofu Code, and Bash Script](./semaphore-template-types.jpg)

---

## 3. Running `playbook.yml` Live From the Browser

Clicking **Run** (with `Dry Run` unchecked) executed the exact same `ansible/playbook.yml` against both containers inside Docker and streamed colorized logs right in the browser:

![Semaphore UI Task #1 Success log showing PLAY RECAP ok=10 changed=5 on web1 and web2 with env semaphore-ui](./semaphore-task-success.jpg)

- `web1`: `ok=10 changed=5 unreachable=0 failed=0`
- `web2`: `ok=10 changed=5 unreachable=0 failed=0`

And verifying from the terminal proved the new `semaphore-ui` env went live on both targets:

![Terminal curl showing web1 and web2 returning status ok and env semaphore-ui](./semaphore-curl-verify.jpg)

- `http://127.0.0.1:8101/health` → `{"status":"ok","host":"web1","env":"semaphore-ui"}`
- `http://127.0.0.1:8102/health` → `{"status":"ok","host":"web2","env":"semaphore-ui"}`

---

## 4. Semaphore UI vs. AWX (Including DAGs & CE vs. Pro)

- **Core job:** both give you a Web UI, encrypted credential store, schedules, RBAC, and live job logs.
- **DAG / multi-step workflows:**
  - **AWX:** **built-in & free** (`Workflow Job Templates` with `On Success`, `On Failure`, `Always`, parallel branches, and convergence).
  - **Semaphore UI (free CE):** runs individual Task Templates independently.
  - **Semaphore UI (Pro — paid):** includes **Workflows Pro** (drag-and-drop DAG canvas with Task, Approval, and Delay nodes across Ansible, Terraform, OpenTofu, and Bash).
- **Per-host Summary tab & custom executor images:**
  - **AWX:** **built-in & free** (structured per-host event summaries and Execution Environments).
  - **Semaphore UI (free CE):** raw **LOG** and **DETAILS** tabs only — clicking **SUMMARY** (or configuring a custom **Executor image**) shows a Pro upsell. In fact, Semaphore's **SUMMARY** tab renders fake placeholder `*.prod.example.com` data behind a `"This is DEMO data. Task summary available only in PRO version."` banner even after a green run:

![Semaphore UI CE Task Summary tab showing the Pro-only DEMO data banner with placeholder prod.example.com hosts](./semaphore-summary-pro-preview.jpg)

  *(Good to know so it doesn't alarm you after your first successful run — Task #1 actually passed 100% in the **LOG** tab above!)*
- **Footprint:** **~50 MB** (Semaphore + SQLite) vs. **~4–6 GB RAM** (AWX on Kubernetes).

**Rule of thumb:** lightweight team or multi-tool local/small prod → **Semaphore UI**; enterprise K8s shop needing free DAG workflows & Red Hat support path → **AWX / AAP**.

---

## 5. Architecture: How Semaphore UI Works Under the Hood

```text
Browser UI (localhost:3001)
   |
   v
Semaphore Server (Go binary + Web UI, ~50 MB)
   |-- SQLite / Postgres  (projects, task history, logs, encrypted keys)
   |-- Key Store          (AES-encrypted SSH keys, Vault passwords, cloud creds)
   |-- Scheduler          (cron triggers + webhook / auto-run on Git commit)
   |-- Task Runner        (runs ansible-playbook / terraform / bash directly,
   |                       or delegates to remote Runners in private VPCs)
   |
   +--> Reads repo (/workspace locally, or Git clone in prod)
   +--> SSH (agentless push) --> web1:22 (Python 3 only)
   +--> SSH (agentless push) --> web2:22 (Python 3 only)
```

Compare that with **AWX** on Kubernetes:
- **AWX Web + Task pods** (Django/Python control plane)
- **PostgreSQL** (persistent DB, required)
- **Redis** (task queue / pub-sub)
- **Receptor mesh** + **Execution Environment pods** (isolated container per job run, instead of sharing one host binary)

That extra isolation is *why* AWX needs ~4–6 GB RAM while Semaphore runs comfortably in ~50 MB.

---

## 6. Production Checklist (What Changes Beyond Localhost)

- **Generate a real encryption key:** never use the all-zero `SEMAPHORE_ACCESS_KEY_ENCRYPTION` key from local labs. Generate a random 32-byte base64 key (`head -c 32 /dev/urandom | base64`) and store it in a secret manager—losing it makes all stored credentials unreadable.
- **Database choice:** SQLite is great for a laptop or single tiny instance; switch to **PostgreSQL** or **MySQL** for multi-user production teams and backups.
- **Git repository instead of bind mount:** point Semaphore at a real Git repo (with Deploy Key / token) instead of mounting `./:/workspace:ro`, so every run maps to an immutable commit SHA.
- **Use Runners for private subnets:** put lightweight Semaphore **Runners** inside private AWS VPC subnets so targets (`EC2`) never expose port `22` to the public internet (or pair Ansible with **AWS SSM Session Manager**).
- **Least-privilege RBAC & audit trail:** give developers **Task Runner** permission (can click Run on approved templates) while keeping **Owner/Manager** permissions for editing playbooks and keys.
- **Pinned versions & backups:** pin `semaphoreui/semaphore:v2.x.y` instead of `:latest`, back up both the DB and `SEMAPHORE_ACCESS_KEY_ENCRYPTION`, and enable `--check` (Dry Run) + `--diff` prompts on destructive templates.

---

## 7. Interview Questions (Semaphore UI, AWX & Ansible Automation)

- **1. Why use Semaphore UI or AWX instead of running `ansible-playbook` from a laptop?**
  Centralized **RBAC**, encrypted **Key Store** (devs never copy raw `.pem` files), **audit logs** (who ran what, when, and against which hosts), **scheduled runs**, and consistent execution environments.
- **2. How does Semaphore UI differ from AWX architecturally?**
  Semaphore is a single lightweight Go binary (~50 MB) backed by SQLite/Postgres/MySQL that runs Ansible, Terraform, OpenTofu, Terragrunt, and Bash. AWX (upstream of Red Hat AAP) runs on Kubernetes with Postgres, Redis, Receptor, and per-job **Execution Environment** containers (~4–6 GB RAM).
- **3. What happens if you lose `SEMAPHORE_ACCESS_KEY_ENCRYPTION`?**
  All secrets in the Key Store (SSH keys, passwords, tokens) become undecryptable because Semaphore encrypts them at rest using that key—so backing it up separately from the database is mandatory.
- **4. What is a DAG workflow in automation tools, and which tool gives it for free?**
  A Directed Acyclic Graph chains multiple jobs with conditional edges (`On Success`, `On Failure`, `Always`, parallel branches, and approval gates)—e.g., *Terraform apply → Ansible configure → Smoke test → Slack alert*. **AWX** includes visual DAG `Workflow Job Templates` for free; **Semaphore UI** offers DAGs only in paid **Workflows Pro** (or you chain steps in CI/CD like GitHub Actions).
- **5. How do you run Ansible against private EC2 instances without exposing SSH to the internet?**
  Either deploy a **Runner / AWX Execution Node** inside the private VPC, connect through a bastion/VPN, or replace SSH transport with **AWS Systems Manager (`community.aws.aws_ssm`)** so zero inbound ports need to be opened.
- **6. Why is Semaphore/AWX *not* a replacement for Terraform or Argo CD?**
  **Terraform** provisions cloud infrastructure and tracks state (`terraform.tfstate`); **Ansible + Semaphore/AWX** configures OS/software on VMs/servers (agentless push, no state file); **Argo CD** continuously reconciles Kubernetes manifests from Git (pull-based GitOps).
- **7. How do you make playbook runs safe before applying to production?**
  Run `--check --diff` (Dry Run + Diff prompts in Semaphore/AWX), lint in CI (`ansible-lint`, `--syntax-check`), target a small canary group with `serial: 1` or `--limit`, and keep tasks idempotent (declarative modules or `changed_when:` guards).
- **8. Why did `SEMAPHORE_DB_DIALECT=bolt` fail on newer Semaphore images?**
  BoltDB was deprecated in v2.16 and removed in v2.19+; modern releases (`v2.20+`) require **SQLite**, **PostgreSQL**, or **MySQL**.

*(Publishing note for Medium: crop the Chrome tab bar from the browser screenshots and delete the `Alternate Titles:` block before publishing.)*

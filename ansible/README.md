# Ansible Lab: Agentless Configuration Management & Idempotency (`ansible/`)

Configures **2 local Alpine Linux containers** (`web1`, `web2`) over **real SSH** using an **agentless, idempotent Ansible playbook**—installing Nginx, rendering Jinja2 templates, starting/reloading Nginx via handlers, and verifying `/health`.

## How Ansible Fits Next to Terraform & Argo CD

```mermaid
flowchart LR
    T["Terraform\n(provisions servers/VPC/ALB)"] --> A["Ansible (+ AWX / Semaphore)\n(configures OS, packages, Nginx over SSH)"]
    K["Argo CD\n(syncs K8s manifests from Git)"]
```

- **Terraform** creates infrastructure (VPC, EC2, RDS, ECR, ALB).
- **Ansible** configures OS/servers **agentlessly over SSH** (only Python 3 needed on targets—no daemon/agent!).
- **Argo CD** deploys & syncs **Kubernetes** workloads via GitOps.

## Files

- [`Dockerfile.target`](Dockerfile.target) — minimal `alpine:3.21` SSH target with `openssh-server` + `python3` (key-only auth).
- [`docker-compose.yml`](docker-compose.yml) — runs `web1` (SSH `:2221`, HTTP `:8101`) and `web2` (SSH `:2222`, HTTP `:8102`).
- [`ansible.cfg`](ansible.cfg) — points to `inventory.ini`, uses local gitignored `.ssh/id_ed25519`.
- [`inventory.ini`](inventory.ini) — defines `[web]` group (`web1`, `web2`) and `app_env=local-lab`.
- [`templates/index.html.j2`](templates/index.html.j2) & [`templates/default.conf.j2`](templates/default.conf.j2) — Jinja2 templates using `inventory_hostname`, `app_env`, and Ansible facts (`ansible_distribution`).
- [`playbook.yml`](playbook.yml) — idempotent playbook with handler `Reload nginx` and `uri` `/health` check.
- [`Makefile`](Makefile) — `venv`, `targets-up`, `ping`, `run`, `verify`, `targets-down`.

*(Git safety: `.gitignore` ignores `.venv/`, `ansible/.ssh/`, and `*.retry`—no SSH private keys committed.)*

## Quick Commands

```sh
make -C ansible venv          # one-time: install ansible-core in ansible/.venv
make -C ansible targets-up    # generate local SSH key + start web1 & web2
make -C ansible ping          # verify agentless SSH connectivity
make -C ansible run           # Run 1: changed=5 (installs & configures Nginx)
make -C ansible run           # Run 2: changed=0 (idempotent!)
make -C ansible verify        # curl /health on web1 (:8101) & web2 (:8102)
make -C ansible targets-down  # stop & remove target containers
```

## Verified Idempotency Output

- **Run 1 (fresh containers):**
  `web1: ok=10 changed=5 failed=0` · `web2: ok=10 changed=5 failed=0`
- **Run 2 (exact same playbook again):**
  `web1: ok=8 changed=0 unreachable=0 failed=0 skipped=2`
  `web2: ok=8 changed=0 unreachable=0 failed=0 skipped=2`
- **`make -C ansible verify`:**
  - `http://127.0.0.1:8101/health` → `{"status":"ok","host":"web1","env":"local-lab"}`
  - `http://127.0.0.1:8102/health` → `{"status":"ok","host":"web2","env":"local-lab"}`
  - `http://127.0.0.1:8101/` → `Host: web1 | Env: local-lab | OS: Alpine 3.21.10`

## Real-World Gotchas Caught

1. **Old `pip 20.2.3` in pyenv Python 3.9:** upgrading `pip` in its own step before installing `ansible-core` fixes the `toml` `IndexError`.
2. **Ansible Galaxy `503`:** using `apk info -e` + `apk add --no-cache` with `ansible.builtin.command` keeps the playbook 100% idempotent with zero dependency on `galaxy.ansible.com`.
3. **BusyBox `pgrep -x nginx` mismatch:** Alpine Nginx sets its process title to `nginx: master process nginx`; `pgrep -f '[n]ginx: master'` (quoted for YAML because of `: `) detects it reliably.

## Ansible Architecture (Control Node → Managed Nodes)

```mermaid
flowchart LR
    subgraph CTRL["Control Node (your Mac / AWX / Semaphore)"]
        PB["playbook.yml\n+ templates/ + roles/"]
        INV["inventory.ini\n(or dynamic aws_ec2)"]
        CFG["ansible.cfg\n+ Vault secrets"]
    end

    PB & INV & CFG -->|"SSH (agentless, push)\n+ Python modules"| W1["web1 (Managed Node)\nPython 3 only — no agent"]
    PB & INV & CFG -->|"SSH (parallel forks=5)"| W2["web2 (Managed Node)\nPython 3 only — no agent"]
```

- **Control Node:** machine running `ansible-playbook` (your laptop, CI runner, **AWX**, or **Semaphore UI**).
- **Managed Nodes:** target servers (`web1`, `web2`, EC2)—**no Ansible agent installed**, only SSH + Python 3.
- **Inventory:** list of target hosts/groups (static `inventory.ini` or dynamic `aws_ec2` plugin).
- **Playbook / Play / Task / Module:** YAML defining *desired state*; modules run temporarily over SSH and return `ok` / `changed` / `failed`.
- **Handlers:** special tasks that run **only once at the end of a play** if notified by a changed task (e.g., `Reload nginx`).
- **Roles & Collections:** reusable directory layout for larger playbooks (`tasks/`, `templates/`, `handlers/`, `vars/`).

## Interview Cheat Sheet

1. **Ansible vs. Terraform:** Terraform *provisions* infrastructure (VPC, EC2, ALB, RDS) and tracks **`terraform.tfstate`**; Ansible *configures* software/OS on those servers over SSH with **no state file**.
2. **Why is Ansible "agentless"?** Unlike Puppet/Chef, targets don't run a background daemon—Ansible pushes small Python modules over SSH and deletes them after running.
3. **What is idempotency?** Running the same playbook 10 times produces the exact same end state (`Run 1: changed=5 → Run 2: changed=0`).
4. **Push vs. Pull:** Ansible is **push** by default (control node pushes over SSH); Argo CD / Puppet / Chef are **pull**.
5. **What is Ansible Vault?** Built-in encryption (`ansible-vault encrypt`) for storing secrets safely in Git.
6. **CLI vs. AWX vs. Semaphore UI:** `ansible-playbook` is CLI-only. Teams wanting a web UI, RBAC, schedules, encrypted credentials, and audit logs use **AWX** (open-source Ansible Tower, K8s-heavy), **Red Hat AAP** (enterprise), or **Semaphore UI** (lightweight ~50 MB alternative).
7. **Is `command`/`shell` idempotent by default?** No—always prefer declarative modules (`file`, `template`, `copy`, `service`), or pair `command` with a guard + `when:`/`creates:`/`changed_when:`.

## Screenshots

- [ansible-ping.jpg](./ansible-ping.jpg) — `targets-up` + `ansible web -m ping` (`pong`).
- [ansible-run1-changed.jpg](./ansible-run1-changed.jpg) — Run 1 (`ok=10 changed=5 failed=0`).
- [ansible-run2-idempotent.jpg](./ansible-run2-idempotent.jpg) — Run 2 (`ok=8 changed=0 failed=0`) + `verify`.

## AWS Mapping

| Local Ansible lab | AWS equivalent |
|---|---|
| `web1` / `web2` SSH containers | **EC2 instances** (or via **AWS SSM Session Manager** with zero open SSH ports!) |
| `inventory.ini` (static) | **Dynamic inventory** (`aws_ec2` plugin filtering by tags) |
| `.ssh/id_ed25519` | **AWS Secrets Manager** / **AWX Credentials** |
| Local `ansible-playbook` CLI | **AWX** (open-source Ansible Tower) or **Semaphore UI** |

# Ansible From Scratch Over Real SSH: Watching `changed=5` Become `changed=0`

**Alternate Titles:**
- *Terraform vs. Ansible vs. Argo CD: Building a Local Idempotent Ansible Lab With Docker SSH Targets*
- *Agentless Configuration Management Made Concrete: Configuring Two Alpine Servers With One Playbook*

*Subtitle: Setting up two disposable SSH containers, rendering Jinja2 Nginx configs, and proving true idempotency locally—without touching AWS EC2.*

---

Across this repo, I already covered the other two corners of the DevOps triad:
- **Terraform** creates infrastructure (VPC, ECR, ALB, ECS/EKS).
- **Argo CD** continuously syncs Kubernetes manifests from Git (GitOps).

That left the middle piece: **Ansible**—agentless configuration management over SSH (packages, files, configs, daemons, patching).

---

## 1. Ansible Architecture (Control Node → Managed Nodes)

```text
┌─────────────────── Control Node (Mac / CI / AWX / Semaphore) ───────────────────┐
│  inventory.ini (hosts & vars) · playbook.yml · templates/*.j2 · ansible.cfg     │
└───────────────────────────────────┬─────────────────────────────────────────────┘
                                    │ SSH (agentless push, parallel forks=5)
                     ┌──────────────┴──────────────┐
                     ▼                             ▼
           web1 (:2221 / :8101)          web2 (:2222 / :8102)
           (SSH + Python 3 only)         (SSH + Python 3 only)
```

No agent daemon runs on `web1` or `web2`—Ansible connects over SSH, executes small Python modules, and leaves nothing behind.

### First Check: `ansible web -m ping`

![Terminal starting web1 and web2 SSH containers and getting pong responses from ansible web -m ping](./ansible-ping.jpg)

---

## 2. Two Disposable SSH Targets (Zero EC2 Cost)

Instead of renting two EC2 instances, I ran two tiny `alpine:3.21` containers (`web1` on SSH `:2221` / HTTP `:8101`, `web2` on SSH `:2222` / HTTP `:8102`) with only `openssh-server` and `python3` installed—no Ansible agent on the targets!

`make -C ansible targets-up` generates a local keypair inside gitignored `ansible/.ssh/` and boots both containers with key-only SSH auth.

---

## 3. One Playbook, Two Jinja2 Templates, True Idempotency

`ansible/playbook.yml` configures both servers identically:
1. Checks if `nginx` and `curl` are installed (`apk info -e`); installs only if missing.
2. Ensures `/var/www/html` exists.
3. Renders `index.html.j2` and `default.conf.j2` using `inventory_hostname`, `app_env`, and gathered OS facts (`ansible_distribution`).
4. Triggers the `Reload nginx` handler only if the config template actually changed.
5. Starts Nginx only if `nginx: master` isn't already running.
6. Calls `http://127.0.0.1/health` with `ansible.builtin.uri` to prove the server responds `200`.

### Run 1 vs. Run 2

- **Run 1 (fresh containers):**
  `web1: ok=10 changed=5 failed=0` · `web2: ok=10 changed=5 failed=0`
- **Run 2 (exact same command again):**
  `web1: ok=8 changed=0 unreachable=0 failed=0 skipped=2`
  `web2: ok=8 changed=0 unreachable=0 failed=0 skipped=2`

That **`changed=5` → `changed=0`** transition is **idempotency**: you can run the playbook once or 100 times and always end up in the exact same state.

![Ansible Run 1 PLAY RECAP showing ok=10 changed=5 on web1 and web2](./ansible-run1-changed.jpg)

![Ansible Run 2 PLAY RECAP showing ok=8 changed=0 idempotency and curl verify returning web1 and web2 JSON health](./ansible-run2-idempotent.jpg)

Verifying both servers directly:
- `http://127.0.0.1:8101/health` → `{"status":"ok","host":"web1","env":"local-lab"}`
- `http://127.0.0.1:8102/health` → `{"status":"ok","host":"web2","env":"local-lab"}`
- `http://127.0.0.1:8101/` → `Host: web1 | Env: local-lab | OS: Alpine 3.21.10`

---

## 4. Three Real-World Gotchas I Hit Along the Way

1. **Old `pip 20.2.3` broke `ansible-core` install:** upgrading `pip` in its own command before installing `ansible-core` fixed the `toml` parser crash immediately.
2. **Ansible Galaxy returned `503`:** switching from `community.general.apk` to `apk info -e` + `apk add --no-cache` kept the playbook fully idempotent with zero external Galaxy dependency.
3. **BusyBox `pgrep -x nginx` missed Nginx:** Alpine's Nginx rewrites its process title to `nginx: master process nginx`. Checking `"pgrep -f '[n]ginx: master' >/dev/null"` (double-quoted for YAML because of `: `) made Run 2 cleanly report `changed=0`!

---

## 5. Key Interview Questions (Quick Answers)

- **Ansible vs. Terraform:** Terraform *creates* infra (VPC, EC2, ALB) using a state file; Ansible *configures* OS/apps over SSH without a state file.
- **What does "agentless" mean?** No daemon/agent installed on target servers—just SSH + Python 3.
- **What is idempotency?** Re-running the playbook causes zero unwanted changes (`changed=5 → changed=0`).
- **Handler vs. Task:** A handler runs *once at the end of a play* and only when notified by a task that actually changed (like `Reload nginx`).
- **Secrets in Git:** **Ansible Vault** encrypts secret vars/files at rest.
- **CLI vs. Web UI:** Ansible itself is CLI-only (`ansible-playbook`). For a browser UI, RBAC, schedules, credentials, and audit logs, teams use **AWX** (open-source Ansible Tower), **Red Hat AAP**, or **Semaphore UI** (lightweight alternative).

---

## 6. How This Maps to Production AWS

- Static `inventory.ini` → **AWS EC2 dynamic inventory** (`aws_ec2` plugin selecting hosts by tag).
- SSH key auth on `:22` → **AWS Systems Manager (SSM) Session Manager** (no public port 22 needed!).
- Local `ansible-playbook` CLI → **AWX** (open-source Ansible Tower) or **Semaphore UI** (web UI, RBAC, encrypted credentials, schedules, audit logs).

*(Publishing note for Medium: delete the `Alternate Titles:` block before publishing.)*

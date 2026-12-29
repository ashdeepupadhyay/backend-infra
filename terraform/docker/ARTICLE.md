# Learning Terraform for Real Without an AWS Account: Live Drift Detection on Local Docker

**Alternate Titles:**
- *Terraform From First Principles: `init`, `plan`, `apply`, Drift Healing, and `destroy` on Docker Desktop*
- *I Deleted a Terraform-Managed Container Behind Its Back—Here's Exactly What Happened*

*Subtitle: Experiencing real `terraform.tfstate` and drift detection against Docker Desktop for \$0 before writing a single line of AWS HCL.*

---

You don't need an AWS account (or a credit card) to actually *feel* how Terraform works.

Before writing abstract AWS resources you can't apply yet, I used Terraform's **Docker provider** (`kreuzwerker/docker`) to manage my existing `demo-app:latest` container and network live on Docker Desktop—and ran the full **`init → validate → apply → drift → heal → destroy`** loop for \$0.

---

## 1. Four Tiny Files

In `terraform/docker/`:
- **`providers.tf`**: pins Terraform `>= 1.7.0` and `kreuzwerker/docker ~> 3.0` (locked at `v3.9.0`).
- **`variables.tf`**: `host_port = 8095`, `slow_delay_sec = "0.5"`, `image_name = "demo-app:latest"`, `container_name = "demo-app-tf"`.
- **`main.tf`**:
  - `data "docker_image" "demo_app"` — **reads** the existing local image (doesn't delete it on `destroy`).
  - `resource "docker_network" "tf_net"` — creates `demo-tf-net`.
  - `resource "docker_container" "demo_app"` — creates `demo-app-tf` wired to `demo-tf-net` on `8095:8000`.
- **`outputs.tf`**: prints `container_id`, `container_name`, and `url`.

*(Quick real-world catch: on `kreuzwerker/docker v3.9.0`, `data.docker_image` exports `.id`, not `.image_id`—caught immediately by `terraform validate`!)*

---

## 2. `terraform apply` — Creating Real Resources

Running `terraform apply -auto-approve` created both the bridge network and the container, and printed the outputs:

![Output of terraform apply creating demo-tf-net and demo-app-tf with container_id 9b9c0cf8c3f9](./tf-apply-create.jpg)

- `Plan: 2 to add, 0 to change, 0 to destroy.`
- `container_id = "9b9c0cf8c3f9"`
- `url = "http://127.0.0.1:8095"`

---

## 3. Simulating Drift (`docker rm -f demo-app-tf`)

Next, I called `/health` and `/slow` (`0.511904s`), **deleted the container manually outside Terraform**, and ran `terraform plan`:

![Terminal showing curl responses, docker rm -f demo-app-tf, and terraform plan detecting objects changed outside of Terraform](./tf-drift-detected.jpg)

That single message is why Terraform exists:

```text
Note: Objects have changed outside of Terraform

# docker_container.demo_app has been deleted
  - id = "9b9c0cf8c3f9..." -> null
```

Terraform refreshed its state (`terraform.tfstate`) against Docker, saw that `demo-tf-net` was still healthy, noticed **`demo-app-tf` was missing**, and planned **only `1 to add`**—leaving the network untouched.

---

## 4. Healing Drift With One Command

Running `terraform apply -auto-approve` recreated the container automatically with a fresh ID (`853cc56fe84a`), bringing real infrastructure back in sync with code:

![Output of terraform apply healing drift with Plan 1 to add and new container_id 853cc56fe84a](./tf-drift-healed.jpg)

And `terraform destroy -auto-approve` tore down both managed resources cleanly while leaving `demo-app:latest` intact (because it was a `data` source, not a `resource`).

---

## 5. Two Git Hygiene Rules for Terraform

- **Commit `.terraform.lock.hcl`** — locks exact provider versions so teammates and CI get identical builds.
- **Always `.gitignore` `.terraform/`, `*.tfstate`, `*.tfstate.*`, and `*.tfvars`** — state files can contain secrets and must never be committed to Git.

---

## What's Next

Now that Terraform's lifecycle and state model feel concrete, the next two steps are:
1. **`terraform/aws/`** — real production AWS HCL (`VPC`, `ECR`, `ALB` + `ACM`, `ECS Fargate` `2 → 5`, `CloudWatch`), verified locally with `terraform test` and `mock_provider "aws" {}`.
2. **`argocd/`** — live GitOps auto-sync and drift healing inside `kind`.

*(Publishing note for Medium: delete the `Alternate Titles:` block before publishing.)*

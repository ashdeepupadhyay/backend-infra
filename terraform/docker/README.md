# Live Terraform on Local Docker (`terraform/docker/`)

Hands-on introduction to Terraform's real lifecycle (**`init → fmt → validate → plan → apply → drift → heal → destroy`**) against Docker Desktop—**no AWS account required, \$0 cost**.

## Files

- [`providers.tf`](providers.tf) — pins Terraform `>= 1.7.0` and `kreuzwerker/docker ~> 3.0` (locked at `v3.9.0` in `.terraform.lock.hcl`).
- [`variables.tf`](variables.tf) — configurable `image_name`, `container_name`, `host_port` (`8095`), and `slow_delay_sec` (`"0.5"`).
- [`main.tf`](main.tf) — manages `docker_network.tf_net` (`demo-tf-net`), reads local `demo-app:latest` via `data "docker_image"`, and creates `docker_container.demo_app` (`demo-app-tf`).
- [`outputs.tf`](outputs.tf) — prints `container_id`, `container_name`, and `url`.

## Quick Commands

```sh
cd terraform/docker
terraform init
terraform fmt -check
terraform validate
terraform apply -auto-approve

curl -s http://127.0.0.1:8095/health; echo
curl -s -w "\ntime: %{time_total}s\n" http://127.0.0.1:8095/slow

# Simulate drift (delete container outside Terraform)
docker rm -f demo-app-tf
terraform plan                  # detects drift: 1 to add, 0 to change, 0 to destroy
terraform apply -auto-approve   # recreates demo-app-tf, leaves demo-tf-net intact

# Tear down cleanly
terraform destroy -auto-approve
```

## Key Learnings

1. **State (`terraform.tfstate`) is the source of truth mapping HCL → real IDs.**
   - When `docker rm -f demo-app-tf` deleted container `9b9c0cf8c3f9`, `terraform plan` refreshed state, saw `id = "9b9c0cf8c3f9..." -> null`, and planned **only** `1 to add` (leaving `demo-tf-net` untouched!).
   - Re-applying recreated `demo-app-tf` with a new ID (`853cc56fe84a`).
2. **What to commit vs. ignore in Git:**
   - **Ignore (`.gitignore`):** `.terraform/`, `*.tfstate`, `*.tfstate.*`, `*.tfvars` (state can hold secrets!).
   - **Commit:** `.terraform.lock.hcl` (locks exact provider versions across machines/CI).
3. **`data` vs. `resource`:**
   - `data "docker_image"` **reads** an existing image (`demo-app:latest`) without owning/deleting it on `destroy`.
   - `resource "docker_container"` / `docker_network` are **created, tracked, healed, and destroyed** by Terraform.
4. **Provider attribute catch:** on `kreuzwerker/docker v3.9.0`, `data.docker_image.demo_app` exports `.id` (not `.image_id`).

## Screenshots

- [tf-apply-create.jpg](./tf-apply-create.jpg) — `terraform apply` creating `demo-tf-net` + `demo-app-tf` (`9b9c0cf8c3f9`).
- [tf-drift-detected.jpg](./tf-drift-detected.jpg) — `curl` checks (`0.511904s` `/slow`), `docker rm -f`, and `terraform plan` catching drift (`Objects have changed outside of Terraform`).
- [tf-drift-healed.jpg](./tf-drift-healed.jpg) — `terraform apply` healing drift (`Plan: 1 to add`, new `container_id = "853cc56fe84a"`).

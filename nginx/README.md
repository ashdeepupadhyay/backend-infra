# Docker Compose + Nginx Load Balancer Baseline

Two instances of `demo-app:latest` on a private bridge network (`backend-net`), fronted by Nginx (`nginx:1.27-alpine`) doing shared-memory round-robin load balancing on `http://localhost:8080`.

## Architecture

```mermaid
flowchart LR
    B["Browser / curl"] -->|"localhost:8080\n(client: 192.168.65.1)"| N["nginx :80\n(172.18.0.4)"]
    N -->|"Req 1: DNS 'backend1'\n(HTTP/1.0)"| B1["backend1 :8000\n(no host port)"]
    N -->|"Req 2: DNS 'backend2'\n(HTTP/1.0)"| B2["backend2 :8000\n(no host port)"]
```

## Files

- [`../docker-compose.yml`](../docker-compose.yml)
  - `backend1` — builds `./demo-app` as `demo-app:latest`, attached to `backend-net` (no host port exposed).
  - `backend2` — reuses the same `demo-app:latest` image, attached to `backend-net` (no host port exposed).
  - `nginx` — official `nginx:1.27-alpine`, publishes `8080:80`, mounts `./nginx/nginx.conf` read-only (`:ro`) over `/etc/nginx/conf.d/default.conf`.
  - `networks.backend-net` — custom bridge network with Docker's embedded DNS.
- [`nginx.conf`](nginx.conf)
  - `upstream demo_backend` — defines the backend pool (`backend1:8000`, `backend2:8000`) with `zone demo_backend 64k;` so all Nginx worker processes share round-robin state.
  - `proxy_pass http://demo_backend;` — forwards every request under `location /` to the next backend in the pool, keeping the original path.
  - `proxy_set_header` — forwards `Host`, `X-Real-IP`, and `X-Forwarded-For` so backends can see original request metadata.

## How to Test

Run all commands from the repo root (`backend-infra/`):

```sh
# 1. Validate compose config & start the stack
docker compose config
docker compose up -d
docker compose ps

# 2. Validate Nginx syntax inside the container
docker compose exec nginx nginx -t

# 3. Verify round-robin alternates between backend1 and backend2
for i in 1 2 3 4 5 6; do curl -fsS http://localhost:8080/fast; echo; done

# 4. Verify /health, /slow (~2s), and 404 forwarding
curl -fsS http://localhost:8080/health; echo
curl -fsS -w "\ntime: %{time_total}s\n" http://localhost:8080/slow
curl -i http://localhost:8080/does-not-exist

# 5. Inspect combined logs, then clean up
docker compose logs --tail=20
docker compose down
```

### Verified Output (Sample Run)

- `nginx -t` → `syntax is ok` / `test is successful`
- `docker compose ps` → `backend1` and `backend2` show `8000/tcp` only (internal); `nginx` shows `0.0.0.0:8080->80/tcp`.
- 6× `GET /fast` alternated cleanly across both container IDs:
  ```json
  {"endpoint": "fast", "host": "1c3c6e6921cc"}
  {"endpoint": "fast", "host": "41b3ed43f669"}
  {"endpoint": "fast", "host": "1c3c6e6921cc"}
  {"endpoint": "fast", "host": "41b3ed43f669"}
  {"endpoint": "fast", "host": "1c3c6e6921cc"}
  {"endpoint": "fast", "host": "41b3ed43f669"}
  ```
- `GET /health` → `{"status": "ok", "host": "1c3c6e6921cc"}`
- `GET /slow` → `{"endpoint": "slow", "host": "41b3ed43f669"}` (`time: 2.011588s`)
- `GET /does-not-exist` → `HTTP/1.1 404 Not Found` (`Server: nginx/1.27.5`, body `{"error": "not found"}`)
- `docker compose down` → removed all 3 containers and `backend-infra_backend-net`.

## Key Learnings

1. **Why Docker Compose?**
   - Replaces 5+ manual `docker network` / `docker run` commands with one version-controlled file (`up -d`, `ps`, `logs`, `down`).
   - `Dockerfile` builds **one** image; `docker-compose.yml` wires **multiple** containers together on one machine.
2. **Private backends + single entry point**
   - Neither `backend1` nor `backend2` exposes a host port—only `nginx` binds `8080:80`.
   - `depends_on` only controls **start order** (container started ≠ server listening); real readiness requires health checks.
3. **Docker DNS + `proxy_pass http://demo_backend;`**
   - `demo_backend` is the `upstream` block name (not a real domain).
   - Inside `backend-net`, Docker's embedded DNS resolves Compose service names (`backend1`, `backend2`) to container IPs.
4. **The Nginx `zone` gotcha (why `zone demo_backend 64k;` matters)**
   - `nginx:1.27-alpine` spawns **one worker process per CPU core** (8 workers here, PIDs `21–28`).
   - Without `zone`, each worker keeps its **own** round-robin counter starting at `backend1`—so the first 8 sequential curls can all hit `backend1` before any worker flips to `backend2`.
   - Adding `zone demo_backend 64k;` puts the upstream state in shared memory so round-robin is global across all workers.
5. **Reading the logs like an infra engineer**
   - `nginx-1` sees client IP **`192.168.65.1`** (Docker Desktop's VM host gateway).
   - `backend1-1` and `backend2-1` see client IP **`172.18.0.4`** (Nginx's container IP on `backend-net`), proving traffic actually came through Nginx—which is why `X-Real-IP` / `X-Forwarded-For` headers exist.
   - Backends log **`HTTP/1.0`** while Nginx logs **`HTTP/1.1`**, because Nginx's `proxy_pass` defaults to HTTP/1.0 upstream.
   - The `404` response carries **`Server: nginx/1.27.5`** while keeping the backend's JSON body `{"error": "not found"}`.
6. **Reverse proxy vs. Forward proxy (Ingress vs. Egress)**
   - **Reverse proxy (ingress):** sits in front of **your backend servers**, hiding them from callers (even if the caller is another microservice). Examples: Nginx, AWS ALB, Cloudflare.
   - **Forward proxy (egress):** sits on the **caller's side**, routing outbound traffic to external destinations for IP masking, filtering, or logging. Examples: Squid, corporate proxy, AWS NAT Gateway (for private outbound IP).

## AWS Mapping

| Local Compose lab | AWS equivalent |
|---|---|
| `backend-net` (bridge network) | Private VPC subnet |
| `backend1`, `backend2` (no host ports) | Private ECS tasks / EC2 instances |
| `nginx` (`8080:80`) | Application Load Balancer (ALB) |
| `upstream demo_backend` | ALB Target Group |
| `docker compose` (single machine) | ECS / EKS (multi-machine orchestration) |

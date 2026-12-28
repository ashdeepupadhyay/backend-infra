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

## Edge Rate Limiting & Caching (Lab 2)

Added to [`nginx.conf`](nginx.conf) alongside failover tuning:

- **Shared `server {}` defaults:** `proxy_set_header`, timeouts, and `proxy_next_upstream*` live at server level and are inherited by each `location`.
- **`location = /health`:** never rate-limited or cached (live probe).
- **`location /fast`:** `limit_req_zone $binary_remote_addr zone=api_limit:10m rate=10r/s;` + `burst=10 nodelay;` + `limit_req_status 429;` (overrides Nginx's `503` default).
- **`location /slow`:** `proxy_cache demo_cache;` (`keys_zone=demo_cache:10m`, `max_size=64m`, `inactive=60s`), `proxy_cache_valid 200 10s;`, `proxy_cache_use_stale`, and `add_header X-Cache-Status $upstream_cache_status always;`.

### Test Commands & Measured Results

```sh
docker compose up -d
docker compose exec nginx nginx -t

# /slow caching: MISS (~2s) -> HIT (<10ms, same host ID)
curl -sS -D - -w "\ntime: %{time_total}s\n" http://127.0.0.1:8080/slow | grep -E "HTTP/|X-Cache-Status|endpoint|time:"
curl -sS -D - -w "\ntime: %{time_total}s\n" http://127.0.0.1:8080/slow | grep -E "HTTP/|X-Cache-Status|endpoint|time:"
wrk -t2 -c10 -d5s --latency http://127.0.0.1:8080/slow

# /fast rate limiting: 200s -> 429s
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do curl -s -o /dev/null -w "%{http_code} " http://127.0.0.1:8080/fast; done; echo
wrk -t2 -c10 -d5s --latency http://127.0.0.1:8080/fast
docker compose logs nginx | grep "limiting requests" | head -n 5

docker compose down
```

Measured output (screenshots: [rate-limit-cache-test.jpg](./rate-limit-cache-test.jpg), [rate-limit-logs.jpg](./rate-limit-logs.jpg)):
- `/slow` #1: `X-Cache-Status: MISS`, `host: "7b8364b8b500"`, **`2.032434s`**
- `/slow` #2: `X-Cache-Status: HIT`, `host: "7b8364b8b500"`, **`0.004131s`** (~492× faster)
- `wrk` on cached `/slow`: **`93,262` reqs in `5.10s`** (`18,285.87 req/s`, `p50: 475µs`, `p99: 3.75ms`)
- 15 quick `curl`s on `/fast`: `12 × 200`, then `3 × 429`
- `wrk` on `/fast`: **`104,051` reqs** (`20,396.11 req/s`), **`103,990` `429`s** → only **`61` reqs** reached the backends
- Warning log: `limiting requests, excess: 10.340 by zone "api_limit", client: 192.168.65.1`

### Sizing & Algorithm Notes

- **`$binary_remote_addr`:** stores IPv4 in **4 bytes** (IPv6 in 16 bytes) instead of up to 15/39 bytes as text. Each active IP state is ~64 bytes on 64-bit systems, so `10m` holds ~160,000 IPv4 entries.
- **Picking `rate` & `burst`:** measure real user traffic first (e.g. a page load bursts 5–15 parallel API calls → set `burst` to cover normal bursts, `rate` to cap sustained load). Strict auth endpoints often use `5r/m–1r/s`; standard APIs often use `10–50r/s`.
- **Leaky bucket:** built into Nginx's `ngx_http_limit_req_module` (cannot be swapped for token bucket or sliding window inside `limit_req`). Adding `nodelay` gives token-bucket-like burst handling. For distributed/sliding-window limiting across multiple Nginx nodes, use Redis + Lua (OpenResty), Envoy/Kong, or AWS WAF/API Gateway.

## Local Production-Like HTTPS (Lab 3)

Added TLS termination with `mkcert`, `/etc/hosts`, HTTP/2, and an HTTP→HTTPS redirect:

- [`../docker-compose.yml`](../docker-compose.yml): publishes `"8443:443"` and mounts `./certs:/etc/nginx/certs:ro` (already gitignored via `.gitignore`: `certs/`, `*.pem`, `*.key`, `*.crt`).
- [`nginx.conf`](nginx.conf):
  - Port `80` redirects with `return 301 https://$host:8443$request_uri;`.
  - Port `443 ssl` enables `http2 on;`, `TLSv1.2 TLSv1.3`, and `proxy_set_header X-Forwarded-Proto $scheme;`.
  - Backends stay plain HTTP inside `backend-net` (**TLS termination** at Nginx).

### Setup & Verify

```sh
# One-time setup (requires macOS password)
mkcert -install
mkdir -p certs
mkcert -cert-file certs/demo.local.pem -key-file certs/demo.local-key.pem demo.local localhost 127.0.0.1 ::1
echo "127.0.0.1 demo.local" | sudo tee -a /etc/hosts

# Start & test
docker compose up -d
docker compose exec nginx nginx -t
curl -i http://demo.local:8080/health                                # 301 -> https://demo.local:8443/health
curl -v https://demo.local:8443/health                               # TLSv1.3 + h2 + verify ok (no -k!)
curl -sS -D - --resolve demo.local:8443:127.0.0.1 -w "\ntime: %{time_total}s\n" https://demo.local:8443/slow | grep -iE "HTTP/|x-cache-status|endpoint|time:"
docker compose down
```

### Verified Results & Two Gotchas

Screenshots: [tls-setup-redirect.jpg](./tls-setup-redirect.jpg), [tls-handshake.jpg](./tls-handshake.jpg), [tls-http2-response.jpg](./tls-http2-response.jpg), [tls-browser-secure.jpg](./tls-browser-secure.jpg), [tls-browser-insecure.jpg](./tls-browser-insecure.jpg).

- **`301` redirect:** `http://demo.local:8080/health` → `Location: https://demo.local:8443/health`.
- **TLS handshake:** `TLSv1.3 / AEAD-CHACHA20-POLY1305-SHA256`, `ALPN: server accepted h2`, `subjectAltName: host "demo.local" matched cert's "demo.local"`, `SSL certificate verify ok.`
- **Browser:** Chrome shows **Connection is secure** on `https://demo.local:8443/health` vs. **Your connection to this site is not secure** on plain HTTP `localhost:8001/slow`.
- **Gotcha #1 (HTTP/2 lowercase headers):** HTTP/2 sends `x-cache-status` instead of `X-Cache-Status`—use `grep -i`.
- **Gotcha #2 (macOS `.local` mDNS delay):** `.local` triggers Bonjour/mDNS on macOS, adding a ~**5s** delay in `curl` (`7.057s` MISS = `5s + 2s`; `5.043s` HIT = `5s + 0.04s`). Prefer `.test`/`.localhost` for local domains or pass `--resolve demo.local:8443:127.0.0.1`.

### Before vs. After TLS Termination

| Leg / Detail | Before (HTTP only) | After (TLS termination at Nginx) |
|---|---|---|
| **Browser/curl → Nginx** | Plain HTTP (`http://localhost:8080`, `HTTP/1.1`) | Encrypted HTTPS (`https://demo.local:8443`, `TLSv1.3` + `HTTP/2`) |
| **Plain `http://:8080` request** | Served directly (`200 OK`) | Redirected (`301` → `https://demo.local:8443/...`) |
| **Browser indicator** | Not secure | Connection is secure (`mkcert` CA) |
| **Nginx → `backend1`/`backend2`** | Plain HTTP (`HTTP/1.0`) | Unchanged — still plain HTTP (`HTTP/1.0`) inside `backend-net` |
| **Python `server.py` code** | No TLS/cert code | Unchanged — zero TLS/cert code |
| **Headers sent to backend** | `Host`, `X-Real-IP`, `X-Forwarded-For` | Adds `X-Forwarded-Proto: https` |

Proof in logs: `curl -v` shows `TLSv1.3`, `ALPN: server accepted h2`, and `server: nginx/1.27.5` at the edge, while `docker compose logs backend1 backend2 --tail=5` shows plain `"GET /health HTTP/1.0" 200` on the backend.

### AWS Mapping (TLS)

- `mkcert` CA & certs → **AWS Certificate Manager (ACM)**
- Nginx `listen 443 ssl` → **ALB HTTPS listener** (`X-Forwarded-Proto: https`)
- Port `80` `301` redirect → **ALB HTTP→HTTPS redirect rule**

## System Design Perspective: Layered Rate Limiting, Apigee & AWS

In production, rate limiting and routing are split across layers (**defense in depth**):

```mermaid
flowchart LR
    C["Client (Browser / App)"] --> E["Edge / WAF\n(Cloudflare / AWS WAF / CloudFront)"]
    E --> G["API Gateway\n(Apigee / Kong / AWS API GW)"]
    G --> L["Load Balancer / Proxy\n(ALB / Nginx)"]
    L --> A["Auth Service\n(password + 5-fail lockout)"]
    L --> S["Backend Services\n(/orders, /profile, ...)"]
```

### Public `/auth` vs. Protected APIs (No API Key in the Browser)

- **Why auth endpoints need the strictest limits:** brute-force/credential stuffing, OTP/SMS bombing (direct cost spike), and CPU DoS on slow password hashing (`bcrypt`/`argon2`).
- **Why not rely on a frontend API key on `/auth`:** anything shipped to a public web page is visible in DevTools. Real secret API keys are only for **server-to-server** calls.
- **How each layer protects traffic:**
  - **Public `/auth/login` (no JWT yet):** still passes through the API Gateway (e.g., `api.company.com` points to Apigee, just like `localhost:8080` points to Nginx). Apigee handles **IP-based** `SpikeArrest` / `Quota`, CORS, logging, and routing. The **Auth service** behind it enforces **per-account lockout** (e.g., 5 wrong passwords locks `alice@example.com` regardless of IP) because only it verifies the password hash and owns the user/Redis state.
  - **Protected APIs after login (`/orders`, `/profile`):** Apigee verifies the **JWT / OAuth token** once at the edge and enforces **per-user / per-plan quotas** (e.g., Free vs. Pro tier) before traffic reaches backend services.

### Do You Still Run Nginx Separately on AWS?

**Usually no.** Most teams replace Nginx's jobs with AWS managed services so they don't patch, scale, or keep Nginx HA themselves:
- Load balancing, TLS, health checks, failover → **ALB** (+ ACM certificates)
- Edge response caching → **CloudFront**
- IP/DDoS rate limiting → **AWS WAF**
- Per-user / API-key quotas, JWT auth, analytics → **API Gateway** (or **Apigee** / Kong)

Teams still run Nginx on AWS mainly inside **EKS (Kubernetes Ingress Controller)**, as a thin sidecar for custom rewrites/buffering/static assets (e.g., in front of Gunicorn/uWSGI), or for portable multi-cloud configs.

- [notes-perf.md](notes-perf.md) — Day 2 upstream performance lab (`HTTP/1.1` `keepalive 32`, `request_queue_size = 128`, `TCP_NODELAY` fixing the 40ms Nagle stall): `4,903 → 8,698 req/s`, `p99: 1.01s → 14.37ms`, `/proc/net/tcp: 5,298 → 68`. ([Article draft](ARTICLE-keepalive-perf.md))

## AWS Mapping

| Local Compose lab | AWS equivalent |
|---|---|
| `backend-net` (bridge network) | Private VPC subnet |
| `backend1`, `backend2` (no host ports) | Private ECS tasks / EC2 instances |
| `nginx` (`8080:80`) | Application Load Balancer (ALB) |
| `upstream demo_backend` | ALB Target Group |
| `docker compose` (single machine) | ECS / EKS (multi-machine orchestration) |

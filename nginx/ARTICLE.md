# Putting Nginx in Front of Two Docker Containers: What Actually Happens (and the Round-Robin Gotcha Nobody Warns You About)

**Alternate Titles:**
- *From One Container to a Load-Balanced Stack: Docker Compose & Nginx From First Principles*
- *Reverse Proxy, Docker DNS, and the 8-Worker Surprise in My First Compose + Nginx Lab*

*Subtitle: Wiring two zero-dependency Python backends behind Nginx on a custom bridge network—and reading the logs closely enough to actually understand every hop.*

---

In Part 1, I ran a single zero-dependency Python backend (`demo-app`) inside Docker and traced a request from `localhost:8000` into the container.

The natural next step: run **two** containers from that exact same image behind **Nginx**, hide both backends from my laptop, and watch traffic alternate between them.

Here's the setup, how I tested it, and the genuinely surprising things that showed up in the logs.

---

## 1. Why Docker Compose (and Why Just Two Explicit Services)?

Without Docker Compose, running a private network, two backends, and a load balancer means typing (and remembering) five separate commands every time:

```sh
docker network create backend-net
docker build -t demo-app:latest ./demo-app
docker run -d --name backend1 --network backend-net demo-app:latest
docker run -d --name backend2 --network backend-net demo-app:latest
docker run -d --name nginx --network backend-net -p 8080:80 \
  -v $(pwd)/nginx/nginx.conf:/etc/nginx/conf.d/default.conf:ro nginx:1.27-alpine
```

`docker-compose.yml` puts the whole topology in one version-controlled file:

- `Dockerfile` describes how to build **one** image.
- `docker-compose.yml` describes how to run and wire **multiple** containers on one machine.
- *(In production across many machines, that's ECS or Kubernetes.)*

Here's my entire `docker-compose.yml`:

```yaml
services:
  backend1:
    build: ./demo-app
    image: demo-app:latest
    networks:
      - backend-net

  backend2:
    image: demo-app:latest
    depends_on:
      - backend1
    networks:
      - backend-net

  nginx:
    image: nginx:1.27-alpine
    ports:
      - "8080:80"
    volumes:
      - ./nginx/nginx.conf:/etc/nginx/conf.d/default.conf:ro
    depends_on:
      - backend1
      - backend2
    networks:
      - backend-net

networks:
  backend-net:
    driver: bridge
```

Notice what's **missing** on purpose: `backend1` and `backend2` have **no `ports:` section**. They aren't reachable from my Mac at all—only from inside `backend-net`. Nginx is the single front door on `8080`.

*(Also worth remembering: `depends_on` only waits for a container to **start**, not for the Python server inside it to finish binding port `8000`. Real readiness requires health checks.)*

---

## 2. Understanding `nginx.conf` (and `proxy_pass`)

```nginx
upstream demo_backend {
    # Shared memory across nginx workers so round-robin state is global
    zone demo_backend 64k;
    server backend1:8000;
    server backend2:8000;
}

server {
    listen 80;

    location / {
        proxy_pass http://demo_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

The line that confused me most at first was:

```nginx
proxy_pass http://demo_backend;
```

`demo_backend` isn't a domain name or a container name—it's the name of the `upstream` block above it. That line simply tells Nginx: *"Don't answer this request yourself. Forward it to the next server in `demo_backend`, keep the original path (like `/fast` or `/slow`), wait for the reply, and pass it back to the caller."*

Inside `backend-net`, Docker's embedded DNS resolves the Compose service names (`backend1` and `backend2`) to their internal container IPs automatically.

### The 8-Worker Round-Robin Gotcha

When I first tested this **without** `zone demo_backend 64k;`, something weird happened: all 6 sequential `curl` requests hit the **same** container ID.

Looking at `docker compose logs` explained why immediately: `nginx:1.27-alpine` started **8 worker processes** (one per CPU core, PIDs `21` through `28`). Without a shared-memory `zone`, each worker keeps its **own** round-robin counter starting at `backend1`. So sequential requests can hit fresh workers and all land on `backend1` before any worker gets a second request and flips to `backend2`.

Adding one line—`zone demo_backend 64k;`—puts the upstream state in shared memory so round-robin is global across all 8 workers.

---

## 3. Reverse Proxy vs. Forward Proxy (Ingress vs. Egress)

In this setup, Nginx is a **reverse proxy**—not a forward proxy.

- **Reverse proxy (ingress — traffic coming in):** sits in front of **your backend servers**, hiding them from callers. It doesn't matter whether the caller is a browser or another microservice—if the proxy represents the destination pool, it's a reverse proxy. Examples: Nginx, AWS ALB, Cloudflare.
- **Forward proxy (egress — traffic going out):** sits on the **caller's side**, forwarding outbound calls to external destinations (the public internet, third-party APIs) for IP masking, filtering, or logging. Examples: Squid, corporate proxies, and AWS NAT Gateways (for giving private servers a single outbound IP).

Easy mental trick:
- **In**gress = **reverse** proxy (hides the servers).
- **E**gress = **forward** proxy / NAT (hides the clients).

---

## 4. Testing the Stack Step by Step

From the repo root (`backend-infra/`), I ran:

```sh
docker compose config
docker compose up -d
docker compose ps
docker compose exec nginx nginx -t
```

![Output of docker compose config showing backend1, backend2, nginx bind mount, port 8080 mapping, and backend-net](./compose-config.jpg)

Then I hit `/fast` six times, followed by `/health`, `/slow` (with timing), and a missing path:

```sh
for i in 1 2 3 4 5 6; do curl -fsS http://localhost:8080/fast; echo; done
curl -fsS http://localhost:8080/health; echo
curl -fsS -w "\ntime: %{time_total}s\n" http://localhost:8080/slow
curl -i http://localhost:8080/does-not-exist
```

![Output of docker compose up -d, ps, nginx -t, alternating /fast requests, /health, /slow, and 404 check](./compose-test.jpg)

Results:
- `nginx -t` → `syntax is ok` / `test is successful`
- `GET /fast` × 6 alternated cleanly between both container IDs:
  - `1c3c6e6921cc` → `41b3ed43f669` → `1c3c6e6921cc` → `41b3ed43f669` → `1c3c6e6921cc` → `41b3ed43f669`
- `GET /health` → `{"status": "ok", "host": "1c3c6e6921cc"}`
- `GET /slow` → `{"endpoint": "slow", "host": "41b3ed43f669"}` in **`2.011588s`**
- `GET /does-not-exist` → `HTTP/1.1 404 Not Found` with `Server: nginx/1.27.5` and body `{"error": "not found"}`

Notice how even `/health`, `/slow`, and `/does-not-exist` kept rotating strictly (`1c3c...` → `41b3...` → `1c3c...`).

---

## 5. Three Details Hidden in the Logs

Running `docker compose logs --tail=20` followed by `docker compose down` revealed three great infrastructure clues:

![Output of docker compose logs --tail=20 showing 8 nginx workers, 192.168.65.1 vs 172.18.0.4, HTTP/1.0 upstream, and docker compose down](./compose-logs-down.jpg)

1. **Two different client IPs:**
   - `nginx-1` logged **`192.168.65.1`** (Docker Desktop's VM host gateway).
   - `backend1-1` and `backend2-1` logged **`172.18.0.4`** (Nginx's internal container IP on `backend-net`).
   - That's *why* `X-Real-IP` and `X-Forwarded-For` headers exist—otherwise backends only ever see the load balancer's IP.
2. **`HTTP/1.1` vs. `HTTP/1.0`:**
   - Nginx received `HTTP/1.1` from `curl`, but forwarded **`HTTP/1.0`** to the backends. That's Nginx's default upstream protocol version—something you explicitly bump to `HTTP/1.1` later when enabling keep-alive connections to backends.
3. **Clean teardown:**
   - `docker compose down` removed all three containers *and* the `backend-infra_backend-net` bridge network in one command.

---

## 6. Failover Under Load: The `wrk` Crash Test (and the 98% Outage Trap)

Once round-robin worked, I wanted to see what actually happens when a backend **crashes mid-traffic**. I ran `wrk -t2 -c10 -d10s --latency http://127.0.0.1:8080/fast` and fired `docker compose kill backend2` about 2 seconds in.

Here's what the tuning iterations revealed:

- **Default baseline (`max_fails=1`, `fail_timeout=10s`, `connect=60s`):** `28,811` requests (`2,879 req/s`), `0` `502`s, `1` read error, `p90` jumped from `113.88ms` to `383.53ms`.
- **Aggressive "tuning" (`max_fails=1`, `fail_timeout=30s`, `connect=1s`):** **`169,799` `502`s out of `175,618` requests (96.7% outage!)** in my live run (and `118,100 / 120,369` = 98.1% in an earlier run).
  - Why? When `backend2` died, 100% of load slammed `backend1` (Python's `ThreadingHTTPServer`, whose default TCP backlog `request_queue_size` is only **5**).
  - One connect stalled past `1s`, so `max_fails=1` ejected `backend1` too—for `30s`.
  - With both backends disabled in shared memory (`zone demo_backend 64k`), all 8 Nginx workers returned `502 no live upstreams` at **`17,557 req/s`** (`p50: 465µs`)—a classic reminder that *higher throughput and lower latency can mean you're failing fast, not succeeding fast!*

![Side-by-side wrk run showing 169,799 Non-2xx 502 responses and no live upstreams errors after aggressive failover tuning](./failover-502-outage.jpg)
- **Final balanced config (`max_fails=3`, `fail_timeout=5s`, `connect=3s`, `read/send=5s`, `proxy_next_upstream error timeout http_502 http_503 http_504`, `tries=2`, `timeout=4s`):**
  - My live 2-terminal verification run served **`35,911` requests** (`3,588.66 req/s`), `p50: 2.02ms`, **`0` Non-2xx (`502`s)**, and `Socket errors: connect 0, read 2, write 0, timeout 1`—while `/slow` still succeeded in `2.008219s`.
  - Even better, the logs matched the metrics **1-to-1**: the `2` `read` errors corresponded directly to the `2` `upstream prematurely closed connection while reading upstream` lines (`*20352` and `*8615`). Once a backend dies *mid-response*, no proxy can safely retry it.

![Side-by-side wrk failover test killing backend2 live, showing 0 Non-2xx responses and matching nginx error logs](./failover-tuned-run.jpg)

*(Detailed error-log tail saved in [failover-tuned-logs.jpg](./failover-tuned-logs.jpg); full comparison numbers in [notes.md](./notes.md).)*

### How to Read Those Nginx Error Logs

Every line in the screenshots carries useful clues once you know the anatomy:

```text
nginx-1 | 192.168.65.1 - - [26/Dec/2026:15:10:25 +0000] "GET /fast HTTP/1.1" 502 157 "-" "-" "-"
nginx-1 | 2026/12/26 15:10:25 [error] 25#25: *6004 no live upstreams while connecting to upstream, ...
```

- **`502 157`**: HTTP `502 Bad Gateway` and `157` bytes—Nginx's tiny built-in error page (why `502`s looked so fast).
- **`25#25`**: worker PID `25` (out of 8 workers, PIDs `21–28`). Multiple workers (`25`, `26`, `27`, `22`) failed together because `zone demo_backend 64k` shares upstream health state across all of them.
- **`*6004`**: internal connection ID—lets you pair an `[error]` with its `[warn]` line for the exact same request.
- **`upstream: "http://demo_backend/fast"`** vs. **`"http://172.18.0.3:8000/fast"`**: the group name appears when Nginx has **no** healthy backend left; the IP appears when it actually tried `backend2`.

And what each message actually meant:
- **`Connection reset by peer` (while reading response header):** `backend2` died before sending headers → **retried** on `backend1`.
- **`Connection refused`:** `backend2` was already dead → **retried** on `backend1`.
- **`upstream prematurely closed connection while reading upstream`:** `backend2` died **mid-response** after headers started → **cannot be retried** (caused the `read 2` errors in `wrk`).
- **`upstream server temporarily disabled`:** failure count hit `max_fails`, so Nginx benched that backend for `fail_timeout` seconds.
- **`no live upstreams while connecting to upstream`:** every backend was benched at once → instant **`502`**.

---

## 7. How This Maps to AWS

- `backend-net` (custom bridge network) → **Private VPC subnet**
- `backend1` / `backend2` (no host ports) → **Private ECS tasks / EC2 instances**
- `nginx` (`8080:80`) → **Application Load Balancer (ALB)**
- `upstream demo_backend` → **ALB Target Group**
- `docker compose` (one machine) → **ECS / EKS** (many machines)

---

## What's Next

Now that the 2-backend round-robin and failover baseline works, the next experiments are:
- Increasing Python's `request_queue_size` (or moving off stdlib `ThreadingHTTPServer`) to reduce ~970ms p99 tail latency and backlog drops.
- Enabling `HTTP/1.1` `keepalive` connections between Nginx and upstream backends.
- Dynamic scaling with `docker compose up -d --scale backend=3` + Nginx's `resolver` / `resolve` directive—and eventually moving the exact same `demo-app:latest` image into local **Kubernetes** (`kind` or Docker Desktop K8s) with HPA autoscaling.

*(Publishing note for Medium: Medium doesn't render Markdown tables natively, so the AWS mapping is already formatted as bullets; delete the `Alternate Titles:` block before publishing.)*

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

*[Insert screenshot 1 here: `docker compose config` output showing `backend1`, `backend2`, read-only bind mount for `nginx.conf`, port `8080 -> 80`, and `backend-infra_backend-net`.]*

Then I hit `/fast` six times, followed by `/health`, `/slow` (with timing), and a missing path:

```sh
for i in 1 2 3 4 5 6; do curl -fsS http://localhost:8080/fast; echo; done
curl -fsS http://localhost:8080/health; echo
curl -fsS -w "\ntime: %{time_total}s\n" http://localhost:8080/slow
curl -i http://localhost:8080/does-not-exist
```

*[Insert screenshot 2 here: `docker compose up -d`, `ps`, `nginx -t`, alternating `/fast` responses, `/health`, `/slow`, and `404` output.]*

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

*[Insert screenshot 3 here: `docker compose logs --tail=20` and `docker compose down` output.]*

1. **Two different client IPs:**
   - `nginx-1` logged **`192.168.65.1`** (Docker Desktop's VM host gateway).
   - `backend1-1` and `backend2-1` logged **`172.18.0.4`** (Nginx's internal container IP on `backend-net`).
   - That's *why* `X-Real-IP` and `X-Forwarded-For` headers exist—otherwise backends only ever see the load balancer's IP.
2. **`HTTP/1.1` vs. `HTTP/1.0`:**
   - Nginx received `HTTP/1.1` from `curl`, but forwarded **`HTTP/1.0`** to the backends. That's Nginx's default upstream protocol version—something you explicitly bump to `HTTP/1.1` later when enabling keep-alive connections to backends.
3. **Clean teardown:**
   - `docker compose down` removed all three containers *and* the `backend-infra_backend-net` bridge network in one command.

---

## 6. How This Maps to AWS

- `backend-net` (custom bridge network) → **Private VPC subnet**
- `backend1` / `backend2` (no host ports) → **Private ECS tasks / EC2 instances**
- `nginx` (`8080:80`) → **Application Load Balancer (ALB)**
- `upstream demo_backend` → **ALB Target Group**
- `docker compose` (one machine) → **ECS / EKS** (many machines)

---

## What's Next

Now that the 2-backend round-robin baseline works, the next experiments are all about **failure and performance**:
- What happens when one backend dies mid-traffic? (`max_fails`, `fail_timeout`, active health checks)
- What happens when Nginx's `proxy_read_timeout` is shorter than `/slow`'s 2-second delay? (`504 Gateway Timeout`)
- Enabling `HTTP/1.1` keep-alive connections between Nginx and upstream backends.

*(Publishing note for Medium: replace the three `[Insert screenshot ...]` placeholders with your uploaded terminal screenshots, convert the AWS bullet list or leave as bullets since Medium doesn't render Markdown tables, and delete the `Alternate Titles:` block before publishing.)*

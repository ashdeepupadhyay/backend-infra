# Edge Rate Limiting & Caching With Nginx: Turning a 2-Second Endpoint Into 18,000 req/s (and Stopping 103,990 Requests Cold)

**Alternate Titles:**
- *Nginx `limit_req` and `proxy_cache` From First Principles: Real `wrk` Benchmarks With Zero Frameworks*
- *429 Too Many Requests vs. `X-Cache-Status: HIT`: Stress-Testing Nginx at the Edge Locally*

*Subtitle: Two tiny Nginx blocks turned a 2-second Python endpoint into a 4ms cache HIT at 18k req/s—and blocked 99.94% of abusive burst traffic before it ever touched a backend.*

---

In the last post, I put two zero-dependency Python backends (`demo-app`) behind Nginx with Docker Compose and tuned failover under crash load.

Next, I wanted to test two classic **edge protection** features right inside Nginx—without touching a single line of Python:

1. **Response caching (`proxy_cache`)** on `/slow` (which sleeps `2.0s` per request).
2. **Rate limiting (`limit_req_zone`)** on `/fast` (protecting backends from bursts).

And keep `/health` completely untouched so load balancer probes always stay live.

---

## 1. The Nginx Config

Both zones are defined at the top of `nginx/nginx.conf` (included inside Nginx's `http {}` block):

```nginx
# Edge rate limit: 10 req/s per client IP (10MB stores ~160k IPv4 states)
limit_req_zone $binary_remote_addr zone=api_limit:10m rate=10r/s;

# Edge response cache stored on disk inside the nginx container
proxy_cache_path /var/cache/nginx/demo_cache
    levels=1:2
    keys_zone=demo_cache:10m
    max_size=64m
    inactive=60s
    use_temp_path=off;
```

Then inside `server {}`, shared proxy headers, timeouts, and failover rules sit once at server level so every `location` inherits them automatically:

```nginx
# Never rate-limit or cache health checks
location = /health {
    proxy_pass http://demo_backend;
}

# Rate-limited endpoint: default nginx status is 503 unless overridden to 429
location /fast {
    limit_req zone=api_limit burst=10 nodelay;
    limit_req_status 429;
    limit_req_log_level warn;

    proxy_pass http://demo_backend;
}

# Cached endpoint: turns a 2s backend call into a sub-millisecond edge HIT
location /slow {
    proxy_cache demo_cache;
    proxy_cache_valid 200 10s;
    proxy_cache_use_stale error timeout updating http_502 http_503 http_504;
    add_header X-Cache-Status $upstream_cache_status always;

    proxy_pass http://demo_backend;
}
```

### Quick note on two easy gotchas
- **`limit_req_status 429;`** — Nginx defaults to returning **`503 Service Unavailable`** when rate-limiting unless you explicitly override it to **`429 Too Many Requests`**.
- **`$binary_remote_addr`** — stores each client IP as raw binary (**4 bytes** for IPv4 vs. up to 15 bytes as text), letting `10m` of shared memory hold roughly **160,000** active IP states across all Nginx workers.

---

## 2. Caching `/slow`: `2.03s` → `0.004s` (~492× Faster)

I started the stack (`docker compose up -d`), validated with `nginx -t`, and called `/slow` twice in a row:

```sh
curl -sS -D - -w "\ntime: %{time_total}s\n" http://127.0.0.1:8080/slow | grep -E "HTTP/|X-Cache-Status|endpoint|time:"
curl -sS -D - -w "\ntime: %{time_total}s\n" http://127.0.0.1:8080/slow | grep -E "HTTP/|X-Cache-Status|endpoint|time:"
```

- **Request 1:** `X-Cache-Status: MISS`, `host: "7b8364b8b500"`, **`2.032434s`** (hit the Python backend).
- **Request 2:** `X-Cache-Status: HIT`, **exact same `host: "7b8364b8b500"`**, **`0.004131s`** (served directly by Nginx!).

Then I pointed `wrk` at `/slow` for 5 seconds:

```sh
wrk -t2 -c10 -d5s --latency http://127.0.0.1:8080/slow
```

- **`93,262` requests in `5.10s`** → **`18,285.87 req/s`**
- **`p50: 475µs`**, **`p90: 782µs`**, **`p99: 3.75ms`**

A **2-second** Python endpoint just handled **18,285 requests per second** with sub-millisecond median latency—without Python waking up once after the first call.

![Output of nginx -t, /slow MISS vs HIT timing, cached wrk benchmark at 18,285 req/s, 15 curl burst, and rate-limited wrk run](./rate-limit-cache-test.jpg)

---

## 3. Rate Limiting `/fast`: Stopping 103,990 Requests at the Edge

First, I fired 15 back-to-back `curl` requests:

```sh
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
  curl -s -o /dev/null -w "%{http_code} " http://127.0.0.1:8080/fast
done; echo
```

Output:
```text
200 200 200 200 200 200 200 200 200 200 200 200 429 429 429
```

Why **12** `200`s instead of 10? Because of Nginx's **leaky bucket** algorithm: `burst=10` let 10 burst requests through immediately (`nodelay`), while `rate=10r/s` drained ~2 slots during the fraction of a second those sequential `curl`s took.

Then I ran `wrk` for 5 seconds against `/fast`:

```sh
wrk -t2 -c10 -d5s --latency http://127.0.0.1:8080/fast
docker compose logs nginx | grep "limiting requests" | head -n 5
```

- **`104,051` requests in `5.10s`** (`20,396.11 req/s`)
- **`Non-2xx or 3xx responses: 103,990`**
- Only **`61` requests** (`104,051 - 103,990 = 61`, right around `10 r/s × 5.1s + burst 10`) ever reached the Python backends!
- Nginx warning logs showed exact bucket overflow:
  ```text
  [warn] 23#23: *127 limiting requests, excess: 10.340 by zone "api_limit", client: 192.168.65.1
  ```

![Output of cached wrk run, 15 curl burst showing 200s then 429s, rate-limited wrk blocking 103,990 requests, limiting requests warnings, and docker compose down](./rate-limit-logs.jpg)

---

## 4. How the Leaky Bucket Works (and Its Limits)

Nginx's `ngx_http_limit_req_module` implements the **leaky bucket** algorithm under the hood—it isn't configurable to a different algorithm inside open-source `limit_req`:

- Think of a bucket holding `burst=10` drops with a hole draining `rate=10r/s` drops per second.
- Each request pours 1 drop in. With `nodelay`, burst requests proceed immediately instead of being queued; once `excess` exceeds `10` (like `10.340` above), Nginx instantly replies **`429`**.
- Note: `limit_req_zone` is only shared across workers on **one** Nginx instance. For multi-node/distributed rate limiting or strict sliding-window/token-bucket algorithms, teams typically move to **Redis + Lua (OpenResty)**, **Envoy/Kong**, or managed edge services.

---

## 5. Two Production Caveats Worth Knowing

1. **Docker Desktop client IP (`192.168.65.1`):** locally, every request arrives from Docker Desktop's VM gateway, so all callers share one rate-limit bucket. In production behind a CDN/ALB, configure Nginx's `real_ip` module to read the real client IP from `X-Forwarded-For`—otherwise one noisy user can trigger `429`s for everyone.
2. **Cache stampede (thundering herd):** when a hot cached key expires after `10s`, hundreds of concurrent requests can all see `MISS` at once and slam the backend. Adding `proxy_cache_lock on;` lets only one request refresh the cache while others wait briefly.

---

## 6. System Design Perspective: Auth, API Gateways (Apigee), and AWS

When you zoom out from one laptop to a real production architecture, Nginx's jobs split across **multiple layers** ("defense in depth"):

```text
Client (Browser / Mobile App)
  → Edge / WAF / CDN (Cloudflare, AWS WAF, CloudFront)  # block IP floods + cache responses
  → API Gateway (Apigee, Kong, AWS API Gateway)         # routing, CORS, JWT checks, quotas
  → Load Balancer (AWS ALB or Nginx)                    # TLS, health checks, failover
  → Backend Services (Auth Service, Orders, etc.)       # business rules & per-account limits
```

### What about public `/auth` endpoints?
Auth endpoints (`/login`, `/signup`, `/otp`, `/forgot-password`) should be the **most strictly rate-limited** routes—to stop brute-force guessing, OTP/SMS bombing, and CPU DoS on slow password hashing (`bcrypt`/`argon2`).

The catch: a public login page has **no JWT**, and you can't hide a secret API key in browser code (anyone can see it in DevTools). So each layer uses the key it actually controls:

- **Before login (`POST /auth/login`):** traffic still goes through the API gateway (DNS for `api.yourcompany.com` points to Apigee, just like `localhost:8080` points to Nginx). Apigee applies **IP-based** `SpikeArrest`/`Quota`, CORS, logging, and routing. Behind it, the **Auth service** enforces **per-account lockout** (e.g., 5 wrong passwords locks `alice@example.com` regardless of IP) because only the Auth service verifies the password hash.
- **After login (`/orders`, `/profile`, …):** every call carries a `Bearer <JWT>`. Now Apigee verifies the token once at the edge and enforces **per-user / per-plan quotas** (Free vs. Pro)—plus handles true secret API keys for server-to-server partner APIs.

### In real AWS, do you still run Nginx separately?
**Usually no.** Most teams swap Nginx's features for managed services so they don't have to patch, scale, or keep Nginx highly available themselves:

- **Load balancing, TLS, failover, health checks** → **AWS ALB** (with ACM certificates)
- **Edge caching (`proxy_cache`, `X-Cache-Status`)** → **Amazon CloudFront** (`X-Cache: Hit/Miss from cloudfront`)
- **Edge rate limiting (`limit_req_zone`)** → **AWS WAF** rate-based rules
- **Per-user/API-key quotas & JWT auth** → **AWS API Gateway** (or **Apigee** / Kong)

Where Nginx *still* shows up on AWS: inside **EKS (Kubernetes Ingress Controller)**, as a thin sidecar for custom rewrites/buffering/static files (e.g., in front of Python Gunicorn/uWSGI), or when teams want identical, portable configs across clouds.

Learning Nginx locally still pays off immediately—every managed cloud gateway implements these exact same concepts (upstreams, timeouts, retries, caching, and rate limiting), just without you managing the box.

*(Publishing note for Medium: Medium handles these bullets natively—just delete the `Alternate Titles:` block before publishing.)*

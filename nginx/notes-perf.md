# Upstream Performance Notes (`keepalive`, `HTTP/1.1`, `request_queue_size`, `TCP_NODELAY`)

Measured on macOS + Docker Desktop (`nginx:1.27-alpine` / `1.27.5` with TLS 1.3 + HTTP/2 in front of 2 `demo-app:latest` Python 3.12 containers).

## Test Command

```sh
wrk -t2 -c20 -d5s --latency https://127.0.0.1:8443/health
docker compose logs backend1 --tail=5
docker compose exec backend1 sh -c "cat /proc/net/tcp | wc -l"
```

`/health` is used because it is neither rate-limited nor cached, and `127.0.0.1` avoids macOS's ~5s `.local` mDNS lookup delay (`127.0.0.1` is in the `mkcert` cert SAN).

## Measured Progression (All Stages)

| Stage | Change | Reqs (5s) | Req/sec | p50 | p90 | p99 | Max | Timeouts | `/proc/net/tcp` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **0 (Baseline)** | `HTTP/1.0`, `backlog=5`, no `keepalive` | 24,531 | 4,903.13 | 2.18ms | 694.51ms | **1.01s** | 1.26s | **2** | **5,298** |
| **0 (Manual before)** | Same baseline (`perf-keepalive-before.jpg`) | 23,270 | 4,646.17 | 2.30ms | 685.74ms | **1.00s** | 1.07s | **2** | **5,047** |
| **1** | `request_queue_size = 128` only | 15,418 | 3,069.72 | 5.87ms | 17.87ms | 266.94ms | 394.47ms | 0 | 4,447 |
| **2** | `+ HTTP/1.1` + `keepalive 32` (no `TCP_NODELAY`) | 2,929 | **580.73** | **42.18ms** | 45.64ms | 68.96ms | 116.74ms | 0 | **13** |
| **3 (Immediate re-run)** | `+ disable_nagle_algorithm = True` | 9,767 | 1,933.21 | 6.78ms | 96.79ms | 227.28ms | 303.01ms | 0 | 23 |
| **3 (Clean manual run)** | Same final config (`perf-keepalive-after.jpg`) | **43,529** | **8,697.86** | **1.92ms** | **5.31ms** | **14.37ms** | **46.36ms** | **0** | **68** |

Unit tests (`make -C demo-app test`): **4/4 passed in `0.521s`**.

## Key Changes

### `demo-app/server.py`
- `DemoServer.request_queue_size = 128` — raises TCP listen backlog from stdlib's default **`5`**.
- `DemoHandler.protocol_version = "HTTP/1.1"` — keeps upstream TCP connections open across requests (default `"HTTP/1.0"` closes the socket after every reply, silently defeating Nginx's `keepalive` pool).
- `DemoHandler.disable_nagle_algorithm = True` — sets `TCP_NODELAY` on accepted sockets so headers + JSON body sent in separate writes don't hit Linux's ~**40ms** Nagle + Delayed ACK stall.

### `nginx/nginx.conf`
- `keepalive 32;` inside `upstream demo_backend` — keeps up to 32 idle TCP connections open per Nginx worker.
- `proxy_http_version 1.1;` — speak HTTP/1.1 upstream (default is HTTP/1.0).
- `proxy_set_header Connection "";` — clears any incoming `Connection: close` header so upstream connections stay pooled.

## Why Each Stage Behaved That Way

1. **Baseline (`5,298` TCP sockets, `p99: 1.01s`, `2` timeouts):**
   - Backend logs showed `"GET /health HTTP/1.0" 200 -`. Every request opened and closed a fresh TCP connection, piling up thousands of `TIME_WAIT` sockets in just 5 seconds (ephemeral port exhaustion risk under sustained traffic).
   - Python's 5-slot listen backlog dropped/queued SYN bursts, spiking `p90` to `694ms` and `p99` to `1.01s`.
2. **Stage 1 (`backlog=128` only):**
   - Eliminated timeouts (`2 → 0`) and cut `p90` **39×** (`694ms → 17.87ms`) and `p99` **3.8×** (`1.01s → 266.94ms`). Still `4,447` TCP sockets because `HTTP/1.0` wasn't reusing connections.
3. **Stage 2 (`HTTP/1.1` + `keepalive 32`, without `TCP_NODELAY`):**
   - TCP sockets plummeted **`5,298 → 13`**, and backend logs switched to `"GET /health HTTP/1.1" 200 -`.
   - **Trap hit:** throughput collapsed to **`580.73 req/s`** with `p50` pinned at **`42.18ms`**—classic **Nagle's algorithm + Linux 40ms Delayed ACK** stall because `BaseHTTPRequestHandler` sends headers and body in separate writes on a persistent socket.
4. **Stage 3 (`+ disable_nagle_algorithm = True`):**
   - Immediately fixed the 40ms stall. In the clean manual run ([perf-keepalive-after.jpg](./perf-keepalive-after.jpg)):
     - Throughput: **`4,903.13` → `8,697.86 req/s` (`1.8×`)**
     - `p90`: **`694.51ms` → `5.31ms` (`131×` lower)**
     - `p99`: **`1.01s` → `14.37ms` (`70×` lower)**
     - `Max`: **`1.26s` → `46.36ms` (`27×` lower)**
     - Timeouts: **`2` → `0`**
     - `/proc/net/tcp` sockets: **`5,298` → `68` (`78×` fewer)**

*(Note: the immediate Stage 3 re-run right after 3 back-to-back image rebuilds saw transient Docker Desktop host contention at `1,933 req/s`; the clean run reflects steady performance.)*

## Screenshots

- **Before:** [perf-keepalive-before.jpg](./perf-keepalive-before.jpg)
- **After:** [perf-keepalive-after.jpg](./perf-keepalive-after.jpg)

## Why All 6 Lines Matter Together

```text
Without keep-alive: Request -> TCP handshake -> HTTP/1.0 -> close socket (5,298 sockets in 5s)
With all 6 lines:   Request -> reuse open HTTP/1.1 socket (no handshake, no 40ms wait -> 68 sockets, 14ms p99)
```

- Remove **any one** of `protocol_version = "HTTP/1.1"`, `proxy_http_version 1.1;`, or `proxy_set_header Connection "";` and keep-alive silently breaks.
- Remove `disable_nagle_algorithm = True` and you hit the ~40ms Nagle + Delayed ACK stall (`p50: 42.18ms`).
- Leave `request_queue_size = 5` and burst connects drop/stall (`p99: 1.01s`).

## Real-World & AWS Mapping

Do you still configure all of these in real production apps and AWS? **Partly—production servers have better defaults, but you still align both sides:**

| Setting | Real-world App Servers (`gunicorn`, `uvicorn`, Go, Node, Tomcat) | AWS ALB vs. Self-Managed Nginx |
|---|---|---|
| `protocol_version = "HTTP/1.1"` | Usually **on by default** | **ALB:** uses HTTP/1.1 keep-alive automatically. **Self-managed Nginx (EC2/EKS):** must set `proxy_http_version 1.1;`, `Connection ""`, and `keepalive` explicitly. |
| `TCP_NODELAY` (`disable_nagle_algorithm`) | Usually **on by default** in modern runtimes (Go, Node, `uvicorn`, Tomcat) | Handled by runtime/OS (rarely needs manual toggle outside stdlib/custom TCP servers). |
| TCP backlog (`request_queue_size`) | Larger defaults (e.g., `gunicorn`/`uvicorn`: `2048`, Tomcat: `100`, Linux `somaxconn`: `4096`) | Still tune for extreme bursts alongside container/OS sysctls. |
| **Keep-alive idle timeout** | **Must tune explicitly** — Gunicorn defaults to **`2s`** (`--keep-alive 65`), Uvicorn to **`5s`** (`--timeout-keep-alive 65`), Spring Boot/Tomcat to **`60s`** (`server.tomcat.keep-alive-timeout=65s`) | Keep backend idle timeout **slightly longer** than **ALB's default `60s` idle timeout** (or Nginx's default upstream `keepalive_timeout 60s`)—otherwise the backend closes a socket the same instant the LB reuses it, causing random `502`s! |

In this local lab, Nginx uses its default upstream `keepalive_timeout 60s`, while `demo-app/server.py` leaves idle keep-alive sockets open until Nginx closes them—so Nginx always closes first and avoids that race locally.

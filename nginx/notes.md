# Nginx Failover Tuning Notes (`wrk` Experiments)

Measured on macOS + Docker Desktop (`nginx:1.27-alpine` / `1.27.5`, 2 `demo-app:latest` backends running Python 3.12 `ThreadingHTTPServer`).

## Test Method

- Steady state: `wrk -t2 -c10 -d5s --latency http://127.0.0.1:8080/fast`
- Crash failover: start `wrk -t2 -c10 -d10s --latency http://127.0.0.1:8080/fast`, then run `docker compose kill backend2` at `t=2s` (SIGKILL to simulate an instant crash).

## Results: Before vs. Tuning Iterations vs. Final

| Run | Nginx Upstream & Timeout Config | Reqs | Req/sec | p50 | p90 | p99 | Non-2xx (`502`) | Socket Errors |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Steady state (2 backends) | Baseline defaults | 12,199 (5s) | 2,435.77 | 2.69ms | 113.88ms | 940.86ms | 0 | none |
| **Before** (`kill backend2`) | Defaults (`max_fails=1`, `fail_timeout=10s`, `connect=60s`, `next_upstream=error timeout`) | 28,811 (10s) | 2,879.33 | 2.25ms | 383.53ms | 973.98ms | 0 | `read 1` |
| Iteration 1 (`kill backend2`) | `max_fails=2`, `fail_timeout=5s`, `connect=2s`, `next_upstream ... http_502/503/504` | 27,851 (10s) | 2,779.21 | 2.33ms | 367.63ms | 962.53ms | **1** (`502`) | `timeout 2` |
| Iteration 2 (`kill backend2`) | `max_fails=1`, `fail_timeout=30s`, `connect=1s`, `next_upstream ... http_502/503/504` | 120,369 (10s) | 11,975.78 | 547µs | 22.11ms | 712.58ms | **118,100** (`502`!) | none |
| **Final** (`kill backend2`) | `max_fails=3`, `fail_timeout=5s`, `connect=3s`, `read/send=5s`, `next_upstream ... http_502/503/504`, `tries=2`, `timeout=4s` | 25,595 (10s) | 2,553.50 | 2.47ms | 432.54ms | 970.96ms | **0** | `timeout 2` |
| **Final (manual verify)** | Same final config (`kill backend2` live in 2nd terminal) | 35,911 (10s) | 3,588.66 | 2.02ms | 454.56ms | 972.76ms | **0** | `read 2, timeout 1` |

`GET /slow` check with final config: `200 OK` in **`2.012871s`** / **`2.008219s`** (safely under `proxy_read_timeout 5s`).

In the manual verification run ([failover-tuned-run.jpg](./failover-tuned-run.jpg), [failover-tuned-logs.jpg](./failover-tuned-logs.jpg)), the **2 `read` socket errors** matched the **exact 2** `upstream prematurely closed connection while reading upstream` log lines (`*20352` and `*8615`)—mid-response disconnects after headers started cannot be retried by any proxy.

## Key Findings

1. **Why baseline had 0 `502`s but 1 `read` error**
   - Nginx's default `proxy_next_upstream` is `error timeout`, so `recv() failed (104: Connection reset by peer) while reading response header from upstream` was silently retried on `backend1`.
   - The 1 `read` error came from `upstream prematurely closed connection while reading upstream` (mid-response crash after headers began—cannot be retried by any proxy).
   - Default `max_fails=1 fail_timeout=10s` benched dead `backend2` for the rest of the 10s test.

2. **The biggest surprise: Iteration 2 caused a 98.1% self-inflicted outage (`118,100` `502`s)**
   - Aggressive settings (`max_fails=1`, `fail_timeout=30s`, `proxy_connect_timeout 1s`) combined with shared memory (`zone demo_backend 64k`) turned a single backend crash into a **total outage**:
     1. `backend2` died → disabled for `30s`.
     2. 100% of `wrk` load hit `backend1` (Python `ThreadingHTTPServer`, whose default TCP listen backlog `request_queue_size` is only **5**).
     3. One connect to `backend1` stalled past `1s` → `max_fails=1` disabled `backend1` too for `30s`.
     4. With both nodes down in shared memory, all 8 Nginx workers returned `502 Bad Gateway` (`no live upstreams`) at ~12k req/s until the test ended.
   - **Lesson:** never tune `max_fails` and `proxy_connect_timeout` aggressively without considering backend concurrency/backlog and shared-zone blast radius.

3. **Why the final config (`max_fails=3 fail_timeout=5s`, `connect=3s`) worked**
   - Avoided ejecting the healthy survivor (`0` `502`s, `0` `no live upstreams`).
   - Kept `proxy_next_upstream error timeout http_502 http_503 http_504` with `proxy_next_upstream_tries 2` and `proxy_next_upstream_timeout 4s` to retry idempotent upstream failures without retry storms.
   - The `2` client-side `wrk` timeouts occurred when Nginx waited `proxy_connect_timeout 3s` on dead `backend2` (longer than `wrk`'s default 2s request timeout) before failing over.

## Follow-up Ideas (Day 2)

- Increase Python `DemoServer.request_queue_size` (e.g., `128`) or move off stdlib `ThreadingHTTPServer` to reduce the ~950ms p99 tail latency and SYN backlog drops.
- Add `keepalive` + `proxy_http_version 1.1` for upstream connections.
- Test `max_fails=3 fail_timeout=5s` with `proxy_connect_timeout 2s` against a **blackholed/paused** container (`docker compose pause backend2`).
- Note: `proxy_next_upstream` retrying `http_502/503/504` is safe for idempotent `GET` requests, but use caution with non-idempotent `POST` requests.

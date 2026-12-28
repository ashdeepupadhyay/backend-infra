# Why Turning On Nginx `keepalive` Made My API 8× Slower (and How `TCP_NODELAY` Took `p99` From `1.01s` to `14ms`)

**Alternate Titles:**
- *Cutting `p99` Latency by 70× and TCP Sockets by 78×: Nginx `keepalive`, `HTTP/1.1`, and the 40ms Nagle Trap*
- *I Enabled HTTP/1.1 Keep-Alive Between Nginx and Python—Here's What Actually Happened*

*Subtitle: A controlled 4-stage `wrk` experiment that dropped `TIME_WAIT` sockets from `5,298` to `68`, boosted throughput 1.8×, and caught two classic systems bugs along the way.*

---

In Day 1, I noticed two quiet clues sitting in my logs while testing a minimal Python backend behind Nginx:

1. Backends were logging **`HTTP/1.0`**—meaning Nginx opened and tore down a brand-new TCP connection for every single request.
2. Under just 20 concurrent connections, `/health` had a **`1.01s` `p99` latency** and **`5,298` TCP sockets** piled up inside one container after just 5 seconds.

So for Day 2, I ran a controlled experiment changing **one variable at a time**—and accidentally walked straight into one of the most famous performance traps in TCP networking.

---

## The Baseline ("Before")

Test command against the full HTTPS/TLS 1.3 + HTTP/2 stack (`127.0.0.1` avoids macOS's 5s `.local` mDNS delay):

```sh
wrk -t2 -c20 -d5s --latency https://127.0.0.1:8443/health
docker compose logs backend1 --tail=5
docker compose exec backend1 sh -c "cat /proc/net/tcp | wc -l"
```

Baseline results (`HTTP/1.0`, `request_queue_size = 5`, no Nginx `keepalive`):
- **Requests/sec:** `4,903.13` (`24,531` requests in `5.00s`)
- **Latency:** `p50: 2.18ms`, `p90: 694.51ms`, **`p99: 1.01s`**, `max: 1.26s`
- **Timeouts:** `2`
- **TCP sockets (`/proc/net/tcp`):** **`5,298`** (mostly `TIME_WAIT` churn—a fast path to ephemeral port exhaustion in production!)

*[Insert Before screenshot here once captured: `nginx/perf-keepalive-before.jpg`]*

---

## Stage 1: Raise Python's TCP Listen Backlog (`request_queue_size = 128`)

Python's stdlib `ThreadingHTTPServer` inherits `request_queue_size = 5`—only 5 pending TCP connections fit in the accept queue at once. Bumping it in `demo-app/server.py`:

```python
class DemoServer(ThreadingHTTPServer):
    allow_reuse_address = True
    request_queue_size = 128
```

Result:
- Timeouts dropped **`2 → 0`**.
- `p90` plunged **39×** (`694.51ms → 17.87ms`) and `p99` dropped **3.8×** (`1.01s → 266.94ms`).
- Still **`4,447` TCP sockets** because every request was still `HTTP/1.0`.

---

## Stage 2: Enable Real `HTTP/1.1` Keep-Alive (and Hit the 40ms Wall)

**Gotcha #1:** Adding `keepalive 32;` in Nginx alone does **nothing** if the backend speaks `HTTP/1.0`—Python's `BaseHTTPRequestHandler.protocol_version` defaults to `"HTTP/1.0"` and closes the socket after every response.

So I updated both sides:

In `nginx/nginx.conf`:
```nginx
upstream demo_backend {
    zone demo_backend 64k;
    server backend1:8000 max_fails=3 fail_timeout=5s;
    server backend2:8000 max_fails=3 fail_timeout=5s;
    keepalive 32;
}

server {
    # ...
    proxy_http_version 1.1;
    proxy_set_header Connection "";
}
```

In `demo-app/server.py`:
```python
class DemoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
```

I re-ran `wrk`. Backend logs switched to **`"GET /health HTTP/1.1" 200 -`**, and TCP sockets collapsed from **`5,298` → `13`**!

**And then throughput crashed to `580.73 req/s`—8× slower than baseline.**

The giveaway was the latency distribution:
- `p50: 42.18ms`
- `p75: 43.47ms`
- `p90: 45.64ms`

Every single request was stuck waiting **~40ms**. That's the textbook **Nagle's Algorithm + Linux 40ms Delayed ACK** deadlock:
1. `BaseHTTPRequestHandler` sends HTTP headers and the JSON body in **separate writes** on a persistent socket.
2. Nagle holds back the second tiny packet until the client ACKs the first.
3. Linux on the Nginx side waits **40ms** (delayed ACK timer) hoping to piggyback the ACK.
4. *(Under `HTTP/1.0`, closing the socket forced an immediate flush—keep-alive exposed the bug!)*

---

## Stage 3: One Line Fix (`disable_nagle_algorithm = True`)

Python's `StreamRequestHandler` already has a built-in switch to set `TCP_NODELAY`:

```python
class DemoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
```

Re-running the exact same `wrk` benchmark gave completely transformed numbers:

![Output of tuned wrk run showing 8,697.86 req/s, 14.37ms p99, HTTP/1.1 backend logs, 68 TCP sockets, and docker compose down](./perf-keepalive-after.jpg)

### Before vs. After (Clean Run)
- **Requests/sec:** `4,903.13` → **`8,697.86`** (**1.8× higher**)
- **p50 latency:** `2.18ms` → **`1.92ms`**
- **p90 latency:** `694.51ms` → **`5.31ms`** (**131× lower**)
- **p99 latency:** `1.01s` → **`14.37ms`** (**70× lower**)
- **Max latency:** `1.26s` → **`46.36ms`** (**27× lower**)
- **Timeouts:** `2` → **`0`**
- **`/proc/net/tcp` sockets:** `5,298` → **`68`** (**78× fewer**)

*(Note: I also saw one noisy intermediate run at `1,933 req/s` right after back-to-back Docker rebuilds—always re-run benchmarks on a quiet host before trusting a single number! Full log of every stage is in [notes-perf.md](./notes-perf.md).)*

---

## All 6 Lines Together (and What Breaks If You Drop One)

```text
Without keep-alive: Request → TCP handshake → HTTP/1.0 → close socket (5,298 sockets in 5s)
With all 6 lines:   Request → reuse open HTTP/1.1 socket (no handshake, no 40ms wait → 68 sockets, 14ms p99)
```

- Remove **any one** of `protocol_version = "HTTP/1.1"` (`server.py`), `proxy_http_version 1.1;` (`nginx.conf`), or `proxy_set_header Connection "";` (`nginx.conf`)—and keep-alive silently breaks.
- Remove `disable_nagle_algorithm = True`—and you hit the 40ms Nagle + Delayed ACK stall (`p50: 42.18ms`).
- Leave `request_queue_size = 5`—and burst connections queue/timeout (`p99: 1.01s`).

---

## Do You Still Configure This in Real Apps and AWS?

**Mostly better defaults—plus one critical timeout rule you still configure yourself:**

- **App servers (`gunicorn`, `uvicorn`, Go, Node.js, Spring Boot/Tomcat):**
  - `HTTP/1.1` keep-alive and `TCP_NODELAY` are generally **on by default**.
  - Listen backlogs are much bigger out of the box (e.g., `2048` in Gunicorn/Uvicorn vs. `5` in Python's stdlib `ThreadingHTTPServer`).
- **AWS ALB:**
  - Automatically speaks HTTP/1.1 keep-alive to your targets—you don't need to configure `proxy_http_version 1.1` or `Connection ""` on ALB.
  - **The #1 rule to still tune *inside your app*:** AWS ALB only controls *its own* `idle_timeout` (default **`60s`**)—it cannot reach into your Python or Java runtime. Set your **app server's** keep-alive timeout slightly longer (`65s`):
    - **Python (Gunicorn):** `gunicorn --keep-alive 65 ...` *(default is only **`2s`**!)*
    - **Python (Uvicorn):** `uvicorn --timeout-keep-alive 65 ...` *(default is only **`5s`**!)*
    - **Java (Spring Boot / Tomcat):** `server.tomcat.keep-alive-timeout=65s` *(default is `60s`, right on the boundary!)*
  - Otherwise the backend closes an idle socket at the exact millisecond ALB sends a new request down it—causing random, hard-to-reproduce `502`s!
  - *(In this local lab, Nginx uses its default upstream `keepalive_timeout 60s` while `server.py` waits for Nginx to close idle sockets, so there's no race condition here.)*
- **Self-managed Nginx (EC2 or EKS Ingress):**
  - You **do** still configure `keepalive`, `proxy_http_version 1.1;`, and `proxy_set_header Connection "";`—forgetting any one of those three is one of the most common Nginx misconfigurations in production.

*(Publishing note for Medium: Medium renders these bullets cleanly—delete the `Alternate Titles:` block before publishing, and drop in `perf-keepalive-before.jpg` if you capture a matching baseline screenshot.)*

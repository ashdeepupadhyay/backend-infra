# demo-app

Minimal, zero-dependency Python backend for learning Docker and infrastructure fundamentals.

## Files

- `server.py` — `ThreadingHTTPServer` backend (stdlib only)
  - `GET /health` → `200` `{"status": "ok", "host": "<hostname>"}`
  - `GET /fast` → `200` `{"endpoint": "fast", "host": "<hostname>"}`
  - `GET /slow` → sleeps `SLOW_DELAY_SEC` (default `2.0`), then `200` `{"endpoint": "slow", "host": "<hostname>"}`
  - Anything else → `404` `{"error": "not found"}`
  - Env vars: `PORT` (default `8000`), `SLOW_DELAY_SEC` (default `2.0`)
- `test_server.py` — `unittest` + `urllib.request` tests using an ephemeral port and `SLOW_DELAY_SEC=0.1`
- `Dockerfile` — `python:3.12-alpine`, `WORKDIR /app`, copies `server.py`, exposes `8000`, runs `python -u server.py`
- `Makefile` — `test`, `run`, `build`, `docker-run`, `docker-smoke`

## Quick Commands

```sh
cd demo-app
make test          # run unit tests locally
make run           # run server.py directly on macOS
make build         # build demo-app:latest image
make docker-run    # run container on http://localhost:8000
make docker-smoke  # start temp container, curl all endpoints, clean up
```

### Testing Endpoints Locally

With either `make run` or `make docker-run` running in another terminal:

```sh
curl -s http://localhost:8000/health; echo
curl -s http://localhost:8000/fast; echo
curl -s -w "\ntime: %{time_total}s\n" http://localhost:8000/slow
curl -i http://localhost:8000/does-not-exist   # verify 404 JSON response
```

To test two containers from the same image with different env vars and host ports:

```sh
# Terminal 1 (default SLOW_DELAY_SEC=2.0)
docker run --rm -p 8000:8000 demo-app:latest

# Terminal 2 (override SLOW_DELAY_SEC=0.2)
docker run --rm -e SLOW_DELAY_SEC=0.2 -p 8001:8000 demo-app:latest

# Terminal 3 — compare "host" IDs and response times
curl -s -w "\ntime: %{time_total}s\n" http://localhost:8000/slow
curl -s -w "\ntime: %{time_total}s\n" http://localhost:8001/slow
```

To test directly without `make`:

```sh
cd demo-app
python3 -m unittest discover -v
```

---

## Core Concepts & Notes

### 1. `WORKDIR /app` and Minimal Images

- `/app` is just a **directory path convention**, not a variable—it keeps app files out of `/` (the container's root alongside `/bin`, `/etc`, `/usr`).
- Because `make build` runs `docker build -t demo-app:latest .` from inside `demo-app/`, `COPY server.py .` copies `demo-app/server.py` into `/app/server.py`.
- Only **runtime** files are copied into the image; `test_server.py`, `Makefile`, and `Dockerfile` stay out to keep the image small and clean.
- Best practice: run **one app per container** (a second service gets its own image/container, not another folder in the same container).

### 2. Running Locally vs. Running in Docker

Both execute on your Mac, just in different environments:

| Mode | Command | Runtime | `"host"` value |
|---|---|---|---|
| Directly on macOS | `make run` | Local Python | Your Mac's hostname |
| Inside Docker | `make docker-run` | `python:3.12-alpine` Linux container | Container ID (e.g. `fe3f86930426`) |

### 3. Request Flow (`GET /slow`)

```mermaid
flowchart LR
    B["Browser / curl"] --> M["macOS localhost:8000"]
    M -->|"Docker Desktop (-p 8000:8000)\nvpnkit + Linux NAT"| C["Container :8000\nserver.py (new thread)"]
    M -.->|"Without Docker (make run)"| L["Local python3 :8000\nserver.py (new thread)"]
```

**With Docker (`make docker-run`):**

1. Browser connects to `http://127.0.0.1:8000/slow`.
2. Docker Desktop forwards host port `8000` into its Linux VM and then into container port `8000` (`-p 8000:8000`).
   - **No SSH is used** (though conceptually `-p 8000:8000` works just like `ssh -L 8000:localhost:8000`).
   - Under the hood: a host-side proxy (`vpnkit`/gVisor over a virtual socket) connects macOS to the Linux VM, and Linux NAT (`iptables`/`nftables` + `docker0` bridge) routes traffic to the container's network namespace.
   - That's why container logs show `192.168.65.1` (the Docker Desktop VM gateway) instead of `127.0.0.1`.
3. `ThreadingHTTPServer` spawns a **new thread** for the request so `/fast` and `/health` aren't blocked while `/slow` sleeps.
4. `DemoHandler.do_GET()` sleeps `SLOW_DELAY_SEC`, then sends `200` JSON with `Content-Type` and `Content-Length`.
5. `python -u` flushes stdout immediately so access logs appear right away in the terminal / `docker logs`.
6. Response returns over the same TCP connection back to the browser.

**Without Docker (`make run`):**

- Same steps 1, 3–6, minus step 2—macOS hands the connection directly to your local `python3` process.

*(Note: `docker exec -it <container> sh` also doesn't use SSH; it talks to the Docker daemon over `/var/run/docker.sock`.)*

### 4. Image vs. Container (Build Once, Run Many)

- An **image** (`demo-app:latest`) is a read-only blueprint (like a class).
- A **container** is a running isolated process created from that image (like an instance).
- You can run multiple containers from the exact same image side by side with different host ports and env vars—no rebuild needed:

```sh
docker run --rm -p 8000:8000 demo-app:latest
docker run --rm -e SLOW_DELAY_SEC=0.2 -p 8001:8000 demo-app:latest
```

Inside both containers the app still listens on port `8000`, because each container has its own network namespace. On your Mac, host ports must be unique (`8000` vs. `8001`).

### 5. Layers, Build Cache & Inspection

```sh
docker image history demo-app:latest
docker inspect demo-app:latest
```
![alt text](image-1.png)

![alt text](image.png)
- **`docker image history`** shows stacked layers (newest on top):
  - `CMD`, `EXPOSE`, and `WORKDIR` are `0B` because they only modify image **metadata**.
  - `COPY server.py .` adds actual file data (`2.01kB`).
  - Older layers underneath come pre-built from `python:3.12-alpine`.
  - `<missing>` is normal with BuildKit—only the final image gets an ID.
  - Put slow-changing instructions (base image, dependency installs) above fast-changing ones (`COPY` app code) to maximize cache hits.
- **`docker inspect`** shows full JSON metadata:
  - `Id` / `RepoTags` — exact SHA256 digest and tag.
  - `Config.ExposedPorts` — documents port `8000/tcp` (does **not** publish it to your Mac; `-p` does).
  - `Config.Env` — default env vars inherited from the base image.
  - `RootFS.Layers` — ordered list of filesystem layer hashes.

### 6. Other Key Docker & Infra Fundamentals

- **Lightweight isolation:** On Linux, containers are normal processes isolated with **namespaces** (PID, filesystem, hostname, network) and **cgroups** (CPU/memory limits). On macOS, Docker Desktop runs one shared Linux VM to host all containers.
- **Container-to-container networking:** Containers on the same Docker network reach each other by **service/container name (DNS)**, not `localhost`.
- **Config via env vars:** Keep images identical across environments; inject behavior via `-e` / env vars at runtime.
- **Ephemeral filesystem:** Writes inside a container disappear when it is removed (`--rm`); use **volumes** for persistent data.
- **Stdout logging:** Logs go to `stdout`/`stderr` (read via `docker logs`). `python -u` disables output buffering.

### 7. How This Maps to AWS

| Local Docker lab | AWS equivalent |
|---|---|
| Build `demo-app:latest` once | Push image once to **Amazon ECR** (container registry) |
| Run multiple containers (`8000`, `8001`) | **ECS / EKS** auto-scaler pulls that same image from ECR and starts identical tasks/pods |
| Pass `-e SLOW_DELAY_SEC=0.2` at runtime | Inject env vars / secrets per environment via task definitions or Secrets Manager |
| Manually hit `/health` and ports `8000`/`8001` | **ALB (Application Load Balancer)** polls `/health` and spreads traffic across all healthy containers |

**Production habit:** tag images in ECR with a **git commit SHA or version** (e.g. `demo-app:a1b2c3d`) instead of `:latest`, so auto-scaling always pulls the exact same build.

# What Actually Happens When You Hit `localhost:8000` on a Docker Container?

**Alternate Titles:**
- *Docker From First Principles: One Python File, Two Ports, and What Happens Under the Hood*
- *Understanding Containers Without the Magic: Tracing a Request From Browser to Container (and AWS)*

*Subtitle: Building a zero-dependency Python backend to actually understand Docker networking, image layers, and how local containers map to AWS.*

---

Most Docker tutorials start with a framework, a database, and a `docker-compose.yml` you copy-paste without really understanding what's happening underneath.

I wanted the opposite. So I built the smallest possible backend—one Python file, zero `pip` dependencies—and used it to trace every single layer from my browser to the container, and then map each concept to AWS.

Here's what clicked.

---

## 1. The Minimal Lab: Why Zero Dependencies Helps

The entire backend is a single file (`server.py`) using Python's built-in `ThreadingHTTPServer` with four behaviors:

- `GET /health` → `200` `{"status": "ok", "host": "<hostname>"}`
- `GET /fast` → `200` `{"endpoint": "fast", "host": "<hostname>"}`
- `GET /slow` → sleeps `SLOW_DELAY_SEC` (default `2.0`), then returns `200` `{"endpoint": "slow", "host": "<hostname>"}`
- Anything else → `404` `{"error": "not found"}`

Returning `"host"` turns out to be surprisingly useful. When running directly on macOS, `"host"` is my laptop's hostname. When running in Docker, it's the **container ID**—instant proof of *which* environment handled the request (and later, which replica behind a load balancer).

The `Dockerfile` is just four lines:

```dockerfile
FROM python:3.12-alpine

WORKDIR /app

COPY server.py .

EXPOSE 8000

CMD ["python", "-u", "server.py"]
```

---

## 2. `WORKDIR /app` Isn't Magic

My first question was simple: *why `/app` when my folder is named `demo-app`?*

Because `/app` is just a plain directory path convention inside the container—not a variable. Without `WORKDIR /app`, `COPY server.py .` would drop `server.py` straight into `/` alongside system directories like `/bin`, `/etc`, and `/usr`.

A few other details worth noting:
- On my Mac, the file lives at `backend-infra/demo-app/server.py`.
- Because `docker build -t demo-app:latest .` runs from inside `demo-app/`, the build context's root is `demo-app/`. So `COPY server.py .` places it at `/app/server.py` inside the container.
- Only `server.py` goes into the image. Tests (`test_server.py`), the `Makefile`, and the `Dockerfile` stay out so the image only ships what's needed at runtime.
- As a rule of thumb, you run **one app per container**—a second service gets its own container and image, not another subfolder inside the same container.

---

## 3. Tracing `GET /slow`: Docker vs. Running Locally

When I opened `http://localhost:8000/slow` in my browser with the container running (`docker run --rm -p 8000:8000 demo-app:latest`), the request took this path:

```mermaid
flowchart LR
    B["Browser / curl"] --> M["macOS localhost:8000"]
    M -->|"Docker Desktop (-p 8000:8000)\nvpnkit + Linux NAT"| C["Container :8000\nserver.py (new thread)"]
    M -.->|"Without Docker (make run)"| L["Local python3 :8000\nserver.py (new thread)"]
```

1. Browser connects to `127.0.0.1:8000`.
2. Docker Desktop forwards host port `8000` into its lightweight Linux VM and then into container port `8000`.
3. `ThreadingHTTPServer` spawns a **new thread** so `/fast` and `/health` stay responsive while `/slow` sleeps.
4. `server.py` sleeps for `SLOW_DELAY_SEC` (default `2.0s`), builds the JSON response, and sends it back over the same TCP connection.
5. `python -u` disables stdout buffering so access logs show up immediately in `docker logs` and my terminal.

**Wait—is that SSH port forwarding?**

Not literally—no SSH is involved. Under the hood on macOS, Docker Desktop connects your Mac to its Linux VM using a local virtual socket (`vpnkit`/gVisor networking), and Linux NAT rules (`iptables`/`nftables` + the `docker0` bridge) route traffic into the container's network namespace.

Even `docker exec -it <container> sh` doesn't use SSH; it talks to the Docker daemon over `/var/run/docker.sock`.

*Conceptually*, though, `-p 8000:8000` is the exact same mental model as:

```sh
ssh -L 8000:localhost:8000 <remote-machine>
```

A neat clue in my container logs confirmed this immediately: requests showed up from `192.168.65.1` (Docker Desktop's VM host gateway IP) instead of `127.0.0.1`.

Without Docker (`python3 server.py`), step 2 simply disappears—macOS hands the connection straight to the local Python process.

---

## 4. Peeking Inside the Image

Running two inspection commands made Docker's layer model click instantly.

### `docker image history demo-app:latest`

![Output of docker image history demo-app:latest showing image layers and sizes](./image-1.png)

A few things jump right out:
- **`CMD`, `EXPOSE`, and `WORKDIR` are all `0B`**—they only update image **metadata**, not files on disk.
- **`COPY server.py .` is just `2.01kB`**—the only layer I added with actual file content.
- **19 minutes ago vs. 10 days ago**: everything from `WORKDIR /app` up is my `Dockerfile`; everything below it came pre-built from `python:3.12-alpine` (including the `43.6MB` base layer).
- **`<missing>`** is normal with BuildKit—only the final image (`308c2885d607`) gets an ID; intermediate layers don't.

That's also why layer ordering matters: put slow-changing steps (base image, dependency installs) **above** fast-changing steps (app code) so Docker reuses cached layers and rebuilds stay fast.

### `docker inspect demo-app:latest`

![Output of docker inspect demo-app:latest showing config, ExposedPorts, Env, Cmd, and WorkingDir](./image.png)

`docker inspect` dumps the full JSON blueprint for the image:
- **`Id` & `RepoTags`**: the SHA256 digest that `demo-app:latest` points to.
- **`Config.ExposedPorts`**: `{"8000/tcp": {}}` — just documentation of what port the app listens on. It doesn't open port `8000` on your Mac by itself; `-p` does.
- **`Config.Env`**: environment variables inherited from the base image (like `PYTHON_VERSION=3.12.16` and `LANG=C.UTF-8`).
- **`Config.Cmd` & `Config.WorkingDir`**: `["python", "-u", "server.py"]` inside `"/app"`.

---

## 5. One Image, Two Containers

An **image** is a read-only blueprint (like a class). A **container** is a running, isolated process created from it (like an instance).

That means I can build `demo-app:latest` **once** and run multiple containers side by side on different host ports and with different runtime config—without rebuilding:

```sh
# Terminal 1 — default SLOW_DELAY_SEC=2.0
docker run --rm -p 8000:8000 demo-app:latest

# Terminal 2 — override SLOW_DELAY_SEC=0.2
docker run --rm -e SLOW_DELAY_SEC=0.2 -p 8001:8000 demo-app:latest
```

Both containers still listen on port `8000` **inside** because each container has its own network namespace. Only the **host ports** on my Mac need to be unique (`8000` vs. `8001`).

When I hit both endpoints:

```sh
curl -s -w "\ntime: %{time_total}s\n" http://localhost:8000/slow
curl -s -w "\ntime: %{time_total}s\n" http://localhost:8001/slow
```

- Port `8000` takes ~`2.0s` and returns Container A's ID.
- Port `8001` takes ~`0.2s` and returns Container B's ID.

Same image, completely different runtime behavior via `-e`.

---

## 6. How This Maps Directly to AWS

Everything I did locally translates 1-to-1 to how production container infrastructure works on AWS:

| Local Docker lab | AWS equivalent |
|---|---|
| Build `demo-app:latest` once | Push image once to **Amazon ECR** (container registry) |
| Run multiple containers (`8000`, `8001`) | **ECS / EKS** auto-scaler pulls that same image from ECR and launches identical tasks/pods |
| Pass `-e SLOW_DELAY_SEC=0.2` at runtime | Environment variables & secrets injected per environment (task definitions / Secrets Manager) |
| Manually hit `/health`, `:8000`, and `:8001` | **ALB (Application Load Balancer)** polls `/health` and distributes traffic across healthy containers |

One production habit worth keeping in mind: in ECR, tag images with a **git commit SHA or version** (e.g., `demo-app:a1b2c3d`) instead of `:latest`. That guarantees every container spun up during auto-scaling runs the exact same build.

---

## What's Next

Once you understand a single container's lifecycle, networking, and layers, the next step clicks much faster: running multiple replicas of this exact `demo-app` behind a reverse proxy/load balancer with Docker Compose—and watching `"host"` rotate across containers on every request.

*(Note: when publishing on Medium, you can replace the Mermaid block with a clean screenshot/diagram export if needed, since Medium doesn't render Mermaid natively.)*

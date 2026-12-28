# Observability Lab: JSON Logs, Prometheus & Grafana

Adds structured JSON access logs, an internal Nginx metrics endpoint, a Prometheus scraper + time-series DB, and an auto-provisioned Grafana dashboard to the Compose stack.

## Pipeline

```mermaid
flowchart LR
    N["Nginx :8081/stub_status\n(internal only)"] --> E["nginx-exporter :9113\n(sidecar translator)"]
    E -->|"scrape every 5s"| P["Prometheus :9090\n(time-series DB)"]
    P --> G["Grafana :3000\n(dashboards)"]
    N -.->|"stdout JSON"| L["JSON access logs\n(MISS / HIT / upstream)"]
```

- **Metrics** show *what* is happening over time (`req/s`, active connections, spikes).
- **JSON logs** show *which* specific request was slow/cached/failed (`uri`, `upstream_addr`, `upstream_response_time`, `cache_status`).

## Files

- [`../nginx/nginx.conf`](../nginx/nginx.conf)
  - `log_format json_access escape=json` — structured JSON logs on stdout for HTTPS traffic.
  - Internal `listen 8081; location = /stub_status { stub_status; access_log off; }` (not exposed on the host).
- [`../docker-compose.yml`](../docker-compose.yml)
  - `nginx-exporter` (`nginx/nginx-prometheus-exporter:1.4.2`) — translates `/stub_status` to Prometheus `/metrics` on `:9113`.
  - `prometheus` (`prom/prometheus:v3.2.1`) — `http://localhost:9090`, persisted in `prometheus_data` volume.
  - `grafana` (`grafana/grafana:11.5.2`) — `http://localhost:3000` (`admin` / `admin`), persisted in `grafana_data` volume.
- [`prometheus.yml`](prometheus.yml) — scrapes `nginx-exporter:9113` and `localhost:9090` every `5s`.
- [`grafana/provisioning/datasources/prometheus.yml`](grafana/provisioning/datasources/prometheus.yml) — auto-configures Prometheus datasource.
- [`grafana/provisioning/dashboards/dashboard.yml`](grafana/provisioning/dashboards/dashboard.yml) & [`grafana/dashboards/nginx-overview.json`](grafana/dashboards/nginx-overview.json) — auto-loads the 5-panel `Nginx Overview (demo-app)` dashboard (`Nginx Up`, `Total Requests`, `Active Connections`, `Requests / sec`, `Connection States`).

## How to Run & Verify

```sh
docker compose up -d

# 1. Verify JSON access logs (MISS -> HIT; note --no-log-prefix!)
curl -s https://127.0.0.1:8443/slow >/dev/null
curl -s https://127.0.0.1:8443/slow >/dev/null
docker compose logs --no-log-prefix nginx --tail=4 | grep '{"time"'

# 2. Generate traffic to light up Prometheus & Grafana
wrk -t2 -c20 -d20s https://127.0.0.1:8443/health

# 3. Open in browser:
#    Prometheus targets: http://localhost:9090/targets
#    Grafana dashboard:  http://localhost:3000 (admin / admin) -> Dashboards -> Nginx Overview (demo-app)

docker compose down   # keeps prometheus_data & grafana_data volumes
```

## Key Learnings

1. **Without Nginx, is it the same pattern?**
   - **Yes.** Your own apps expose `/metrics` directly (Python `prometheus_client`, Java Spring Boot Actuator `/actuator/prometheus`, Go `promhttp`, Node `prom-client`)—no exporter needed.
   - Third-party tools without native Prometheus metrics (Nginx, Postgres, Redis, Linux hosts) use an **exporter sidecar**.
2. **What "sidecar" means (do you need a separate EC2/ECS?):**
   - **No.** Think motorcycle + sidecar—it rides right next to the main container:
     - Compose: another container in the same `docker-compose.yml`.
     - AWS ECS: a second container in the **same Task Definition**.
     - Kubernetes: a second container in the **same Pod**.
     - EC2: a small background process (e.g., `node_exporter`) on the **same instance**.
   - Exception: managed DBs you can't SSH into (RDS, ElastiCache) use a small exporter connecting over VPC (or CloudWatch metrics).
3. **`scrape_interval` trade-off (`5s` vs. `15s–30s`):**
   - Configurable globally or per job in `prometheus.yml` (Prometheus default is `1m`).
   - `5s` is great for local labs; production typically uses `15s–30s` to balance freshness vs. CPU/storage cost.
4. **Why `grep '^{'` failed on `docker compose logs`:**
   - Compose prepends `nginx-1 | ` to each line; pass `--no-log-prefix` for clean JSON parsing.

## Observability, Prometheus & Grafana Cheat Sheet

1. **Three Pillars of Observability:**
   - **Metrics** (Prometheus) — cheap numeric counters over time (*"error rate jumped to 5%"*).
   - **Logs** (JSON stdout → Loki / ELK / CloudWatch Logs) — detailed per-request events (*"which request failed and why"*).
   - **Traces** (OpenTelemetry → Jaeger / Grafana Tempo / AWS X-Ray) — follows **one** request across multiple microservices as a waterfall of spans (*"Order Service spent 800ms waiting on Payment Service's DB query"*).
2. **RED & Golden Signals (what to graph):**
   - **R**ate (`req/s`) · **E**rrors (`5xx`/`429` %) · **D**uration (`p50`, `p95`, `p99` — never rely only on averages).
   - Google's 4 Golden Signals adds **Saturation** (CPU, memory, DB pool, queue depth).
3. **4 Prometheus Metric Types:**
   - **Counter:** only increases (resets on restart), e.g., `nginx_http_requests_total` → wrap in `rate(...)`.
   - **Gauge:** goes up and down, e.g., `nginx_connections_active`, memory usage.
   - **Histogram:** bucketed latencies for `p95`/`p99` via `histogram_quantile(...)` (aggregatable across replicas).
   - **Summary:** pre-computed quantiles per instance (harder to aggregate across replicas).
4. **Pull vs. Push:** Prometheus **pulls** (`GET /metrics` every `scrape_interval`), so dead targets immediately show `up == 0`. Short-lived batch/cron jobs push to a Pushgateway instead.
5. **Labels & Cardinality Trap:** never put unbounded values (`user_id`, `request_id`, raw UUID URLs) in metric labels—creates millions of time series and blows up Prometheus RAM. Keep high-cardinality IDs in **logs/traces**, not metrics.
6. **Alerting (`for:` duration):** dashboards are for debugging; alerts wake you up (e.g., `error rate > 1% for 5m`, `up == 0 for 2m`). Always use `for:` to avoid paging on brief blips.
7. **How OpenTelemetry tracks a request across services:**
   - When Service A receives a request, OpenTelemetry creates a **Trace ID** and a **Span**, and automatically attaches a W3C **`traceparent`** HTTP header when calling Service B.
   - Service B reads that header, creates a **child Span** under the same Trace ID, and forwards it to Service C / DB calls.
   - Backends (Jaeger, Grafana Tempo, AWS X-Ray) stitch those spans together into one timeline showing the exact hop-by-hop path and where time was spent.
   - *(Note: Nginx `stub_status` only gives basic connection/request counts—for per-endpoint latency `p99` and `5xx` rates, expose histograms from your app or add OpenTelemetry.)*

## Screenshots

- [grafana-dashboard.jpg](./grafana-dashboard.jpg) — `Nginx Overview (demo-app)` (`UP`, `167508` total requests, `~5.8K req/s` spike, connection states).
- [prometheus-targets.jpg](./prometheus-targets.jpg) — `nginx-exporter:9113` and `prometheus` both `UP`.
- [prometheus-graph.jpg](./prometheus-graph.jpg) — `rate(nginx_http_requests_total[30s])` peaking near `6.5K req/s` (`5,653.46` hovered).
- [wrk-terminal.jpg](./wrk-terminal.jpg) — `165,080` requests (`8,232.54 req/s`, `3.50ms` avg) + clean teardown.
- [json-access-logs.jpg](./json-access-logs.jpg) — `/slow` `MISS` (`2.024s`, `upstream_addr: "172.18.0.2:8000"`) vs. `HIT` (`0.000s`, `upstream_addr: ""`).

## AWS Mapping

| Local Observability lab | AWS equivalent |
|---|---|
| JSON access logs (stdout) | **CloudWatch Logs Insights** / OpenSearch |
| Prometheus (`:9090`) | **Amazon Managed Service for Prometheus (AMP)** / CloudWatch Metrics |
| Grafana (`:3000`) | **Amazon Managed Grafana (AMG)** |
| `nginx-exporter` sidecar | Sidecar container in the same **ECS Task Definition** / **EKS Pod** |

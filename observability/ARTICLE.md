# Observability From Scratch: Adding JSON Logs, Prometheus, and Grafana to Nginx With Zero App Changes

**Alternate Titles:**
- *Seeing Inside Your Stack: Structured JSON Logs, Sidecar Exporters, Prometheus & Grafana Locally*
- *Metrics vs. Logs Made Concrete: Building an Auto-Provisioned Observability Stack in Docker Compose*

*Subtitle: Turning a silent local Nginx + Python lab into a live monitoring stack—without touching a single line of application code.*

---

In the previous labs, I built a Python backend, put two replicas behind Nginx with Docker Compose, tuned failover, added rate limiting and caching, terminated HTTPS with `mkcert`, and cut `p99` latency from `1.00s` to `14.37ms`.

One big question remained: **how do you actually *see* what's happening inside the stack in real time?**

So I added **three pieces** to `docker-compose.yml`—with **zero** changes to `server.py`:
1. **Structured JSON access logs** from Nginx.
2. **Prometheus** (scrapes and stores metrics over time).
3. **Grafana** (auto-provisioned dashboard visualizing those metrics).

---

## 1. Metrics vs. Logs (The Mental Model)

Before touching YAML, one distinction makes everything click:

- **Metrics** (Prometheus + Grafana) tell you ***what*** is happening over time: *"req/s spiked to 6K"* or *"active connections jumped."*
- **Structured JSON logs** tell you ***which specific request*** did what: *"this exact `GET /slow` missed the cache, hit `172.18.0.2:8000`, and took `2.024s`."*

The pipeline looks like this:

```text
Nginx (:8081/stub_status)   → raw connection/request counters
  → nginx-exporter (:9113)  → sidecar translating to Prometheus format
  → Prometheus (:9090)      → scrapes every 5s & stores time-series metrics
  → Grafana (:3000)         → queries Prometheus & draws live dashboards
```

---

## 2. Structured JSON Access Logs (and One `curl` Surprise)

In `nginx/nginx.conf`, I added a JSON `log_format` capturing every field an infra engineer actually searches for:

```nginx
log_format json_access escape=json
    '{"time":"$time_iso8601",'
    '"remote_addr":"$remote_addr",'
    '"scheme":"$scheme",'
    '"method":"$request_method",'
    '"uri":"$request_uri",'
    '"status":$status,'
    '"bytes_sent":$bytes_sent,'
    '"request_time":$request_time,'
    '"upstream_addr":"$upstream_addr",'
    '"upstream_status":"$upstream_status",'
    '"upstream_response_time":"$upstream_response_time",'
    '"cache_status":"$upstream_cache_status"}';
```

Hitting `/slow` twice and printing the logs (remember **`--no-log-prefix`** because Compose prepends `nginx-1 | ` to every line, breaking `grep '^{'`!):

```sh
curl -s https://127.0.0.1:8443/slow >/dev/null
curl -s https://127.0.0.1:8443/slow >/dev/null
docker compose logs --no-log-prefix nginx --tail=4 | grep '{"time"'
```

Look how crystal-clear the `MISS` vs. `HIT` difference is:

![Structured JSON access logs showing /slow MISS hitting 172.18.0.2:8000 in 2.024s versus HIT with empty upstream_addr in 0.000s](./json-access-logs.jpg)

- **Call 1 (`MISS`):** `"request_time":2.024`, `"upstream_addr":"172.18.0.2:8000"`, `"cache_status":"MISS"`.
- **Call 2 (`HIT`):** `"request_time":0.000`, `"upstream_addr":""` (**empty—never touched a backend!**), `"cache_status":"HIT"`.

Because `escape=json` guarantees valid JSON, these lines plug straight into `jq`, Loki, ELK, or CloudWatch Logs Insights.

---

## 3. Prometheus + Sidecar Exporter + Auto-Provisioned Grafana

To expose metrics without exposing them publicly, I added an **internal-only** server block in `nginx/nginx.conf`:

```nginx
server {
    listen 8081;
    server_name _;

    location = /stub_status {
        stub_status;
        access_log off;   # don't spam access logs every 5s
    }
}
```

Then `nginx-exporter` (`nginx/nginx-prometheus-exporter:1.4.2`) scrapes `http://nginx:8081/stub_status` inside `backend-net` and translates it into Prometheus format on `:9113`.

Prometheus scrapes every `5s` (`observability/prometheus.yml`):

```yaml
global:
  scrape_interval: 5s

scrape_configs:
  - job_name: nginx
    static_configs:
      - targets:
          - nginx-exporter:9113
```

### Wait: What Is a "Sidecar" (Do You Need a Separate EC2?)
**No.** Think of a **motorcycle with a sidecar**—it's a tiny helper container deployed *right beside* the main service:
- **Docker Compose:** another small container in the same `docker-compose.yml`.
- **AWS ECS:** a second container inside the **same Task Definition**.
- **Kubernetes:** a second container inside the **same Pod**.
- **EC2:** a small process (like `node_exporter`) on the **same instance**.

And if you monitor your **own** app (Python `prometheus_client`, Java Spring Boot `/actuator/prometheus`, Go `promhttp`, Node `prom-client`), you expose `/metrics` directly and **don't even need an exporter sidecar**.

*(Note on `scrape_interval`: `5s` makes local graphs react immediately; production typically uses **`15s–30s`** to balance visibility against CPU and storage cost.)*

---

## 4. Watching It Light Up Under Load

I verified both targets were **`UP`** in Prometheus (`http://localhost:9090/targets`):

![Prometheus targets page showing nginx-exporter:9113 and prometheus both UP](./prometheus-targets.jpg)

Then I fired a 20-second `wrk` burst (`165,080` requests, **`8,232.54 req/s`**, `3.50ms` avg):

![Terminal running wrk -t2 -c20 -d20s against https://127.0.0.1:8443/health returning 8,232.54 req/s and clean docker compose down](./wrk-terminal.jpg)

Prometheus captured the exact **`rate(nginx_http_requests_total[30s])`** ramp (peaking near `6.5K req/s`, `5,653.46` hovered):

![Prometheus graph plotting rate(nginx_http_requests_total[30s]) spiking to ~6.5K req/s](./prometheus-graph.jpg)

And Grafana (`http://localhost:3000`, pre-provisioned with zero manual clicking!) rendered the whole dashboard—**`UP`**, **`167,508` total requests**, **`~5.8K req/s`**, and **`Connection States`** (`writing` and `waiting`):

![Grafana Nginx Overview dashboard showing UP, 167508 total requests, ~5.8K req/s spike, and writing/waiting connection states](./grafana-dashboard.jpg)

---

## 5. Beyond This Lab: Key Concepts Worth Knowing

- **Three Pillars of Observability:** **Metrics** (Prometheus — *what* is happening), **Logs** (JSON stdout — *which* request failed), and **Traces** (OpenTelemetry — *where* a single request spent time across services).
- **RED & Golden Signals:** always graph **R**ate, **E**rrors, **D**uration (`p50`/`p95`/`p99`, not just averages), plus **S**aturation (CPU, memory, queues, DB pools).
- **Metric Types:** **Counter** (only rises, wrap in `rate(...)`), **Gauge** (up and down), **Histogram** (aggregatable `p99` buckets), and **Summary** (instance-local quantiles).
- **Cardinality Trap:** never put `user_id`, `request_id`, or raw UUID paths in Prometheus labels—they explode RAM. Keep those in logs and traces.
- **Pull vs. Push & Alerting:** Prometheus pulls `/metrics` so dead targets immediately show `up == 0`; alerts (Alertmanager / Grafana) always use a `for:` duration (e.g., `for 5m`) to avoid paging on tiny spikes.
- **How OpenTelemetry connects services:** when Service A calls Service B, OpenTelemetry attaches a W3C **`traceparent`** header carrying a shared **Trace ID**. Each service emits its own **Span** under that Trace ID, so tools like **Jaeger**, **Grafana Tempo**, or **AWS X-Ray** render the entire request across every service and DB call as one timeline.

*(Also note: Nginx's `stub_status` only gives aggregate counts—for per-endpoint `p99` histograms and `5xx` rates, instrument apps directly with Prometheus client libraries or OpenTelemetry.)*

---

## 6. How This Maps to AWS

- **JSON access logs (stdout)** → **CloudWatch Logs Insights** or **OpenSearch**
- **Prometheus (`:9090`)** → **Amazon Managed Service for Prometheus (AMP)** or **CloudWatch Metrics**
- **Grafana (`:3000`)** → **Amazon Managed Grafana (AMG)**
- **`nginx-exporter` sidecar** → second container in the same **ECS Task Definition** or **EKS Pod** (managed DBs like RDS/ElastiCache use CloudWatch or a VPC-connected exporter)

*(Publishing note for Medium: crop the top Chrome tab bar from the 3 browser screenshots before uploading, and delete the `Alternate Titles:` block before publishing.)*

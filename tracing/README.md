# Distributed Tracing Lab (OpenTelemetry + Jaeger)

Completes the **3rd pillar of observability** (Logs → Metrics → **Traces**). A lightweight `gateway-service` calls `demo-backend` (`/fast` and `/slow`), propagates the W3C **`traceparent`** header across both services, and exports spans via OTLP HTTP to **Jaeger**.

*(Kept isolated in `tracing/` so `demo-app/` stays zero-dependency.)*

## Architecture

```mermaid
flowchart LR
    C["curl / Browser"] -->|"GET /checkout"| G["gateway-service :8090"]
    G -->|"GET /fast + traceparent"| B["demo-backend :8000"]
    G -->|"GET /slow + traceparent"| B
    G -.->|"OTLP HTTP :4318"| J["Jaeger :16686"]
    B -.->|"OTLP HTTP :4318"| J
```

## Files

- [`docker-compose.yml`](docker-compose.yml) — `jaeger` (`:16686` UI, OTLP `:4318`), `demo-backend`, and `gateway-service` (`:8090`).
- [`otel_setup.py`](otel_setup.py) — configures `TracerProvider`, `service.name`, `BatchSpanProcessor`, and `OTLPSpanExporter`.
- [`gateway.py`](gateway.py) — creates root span `gateway GET /checkout` and injects W3C `traceparent` on outgoing calls via `TraceContextTextMapPropagator`.
- [`backend.py`](backend.py) — extracts `traceparent`, emits server spans, and wraps the `0.4s` sleep in a child span `simulate-db-query`.
- [`Dockerfile`](Dockerfile) & [`requirements.txt`](requirements.txt) — pinned OpenTelemetry `1.29.0` SDK + OTLP HTTP exporter.

## How to Run & Verify

```sh
docker compose -f tracing/docker-compose.yml up -d --build
curl -s http://localhost:8090/checkout
# Open http://localhost:16686 -> Service: gateway-service -> Find Traces
docker compose -f tracing/docker-compose.yml down
```

## Decoding the W3C `traceparent` Header

Example from the verified run ([checkout-traceparent.jpg](./checkout-traceparent.jpg)):

```text
00-0fed61d98b1bcdb8a8e685847677bcf4-a8c107f182430b44-01
^^ ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ ^^^^^^^^^^^^^^^^ ^^
|  |                                |                +-- flags (01 = sampled)
|  |                                +------------------- parent span ID (16 hex chars)
|  +---------------------------------------------------- trace ID (32 hex chars, shared across ALL hops)
+------------------------------------------------------- W3C version (00)
```

Notice `traceparent_fast` and `traceparent_slow` share the **exact same `trace_id`** (`0fed61d98b1bcdb8a8e685847677bcf4`) with **different parent span IDs** (`a8c107f182430b44` vs `a2c12fda84e47e9d`)!

## Verified Trace Waterfall

Screenshot: [jaeger-waterfall.png](./jaeger-waterfall.png) (exact same trace ID `0fed61d98b1bcdb8a8e685847677bcf4`, **2 services**, **depth 4**, **6 spans**, **`426.06ms`** total):

```text
gateway-service | gateway GET /checkout    | 426.06ms
  ├── gateway-service | HTTP GET /fast     |  19.17ms
  │     └── demo-backend | backend GET /fast      |   2.34ms
  └── gateway-service | HTTP GET /slow     | 405.17ms
        └── demo-backend | backend GET /slow      | 402.88ms
              └── demo-backend | simulate-db-query | 401.93ms
```

## Screenshots

- [checkout-traceparent.jpg](./checkout-traceparent.jpg) — `curl http://localhost:8090/checkout` showing shared `trace_id` and both W3C `traceparent` headers.
- [jaeger-waterfall.png](./jaeger-waterfall.png) — Jaeger trace view proving `401.93ms` of `426.06ms` was spent in `simulate-db-query`.

## Production & AWS Mapping

| Local Tracing lab | Production / AWS equivalent |
|---|---|
| OpenTelemetry SDK (`otel_setup.py`) | **OpenTelemetry** (vendor-neutral standard; zero lock-in) |
| Direct OTLP to Jaeger | **OTel Collector** / **ADOT (AWS Distro for OpenTelemetry)** sidecar |
| Jaeger UI (`:16686`) | **AWS X-Ray**, **Grafana Tempo**, Datadog, Honeycomb |
| `traceparent` header | Works automatically via auto-instrumentation (`opentelemetry-instrument`) |
| 100% sampling (`01`) | **Head/tail sampling** (e.g., 1–10% of normal traffic + 100% of errors/slow traces) |

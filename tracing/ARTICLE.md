# Tracing a Single Request Across Two Services With OpenTelemetry and Jaeger

**Alternate Titles:**
- *Distributed Tracing From Scratch: W3C `traceparent`, Spans, and Jaeger Without Magic Auto-Instrumentation*
- *Completing the 3 Pillars of Observability: Logs, Metrics, and Now a Live Multi-Service Waterfall Trace*

*Subtitle: Manually injecting and extracting W3C `traceparent` headers in two tiny Python services so you can actually see how distributed tracing works under the hood.*

---

In the Observability lab, I added **structured JSON logs** and **Prometheus + Grafana metrics** to Nginx.

That covered *what* happened (req/s spiked) and *which* request failed (exact URI, backend IP, cache `HIT`/`MISS`). One question still wasn't answered:

> **When Service A calls Service B, how do you see one single request travel across both services—and pinpoint which exact line was slow?**

That's the **3rd pillar of observability: distributed tracing**.

---

## 1. The Minimal Two-Service Setup

To keep my original `demo-app/` zero-dependency, I built a small self-contained `tracing/` lab with three containers:

- **`gateway-service` (`:8090`):** exposes `GET /checkout`, calls `/fast` and `/slow` on `demo-backend`, and returns both responses along with the `trace_id` and outgoing `traceparent` headers.
- **`demo-backend` (`:8000`):** serves `/fast` and `/slow` (which creates a child span called `simulate-db-query` sleeping `0.4s`).
- **`jaeger` (`:16686` UI, `:4318` OTLP HTTP):** collects and visualizes all spans.

Instead of hiding everything behind magic auto-instrumentation, I wrote the propagation explicitly using `TraceContextTextMapPropagator`:

```python
# In gateway.py (outgoing call)
headers = {}
propagator.inject(headers)          # writes W3C traceparent header
req = Request(url, headers=headers)
```

```python
# In backend.py (incoming call)
carrier = {k.lower(): v for k, v in self.headers.items()}
parent_ctx = propagator.extract(carrier=carrier)
with tracer.start_as_current_span(f"backend GET {path}", context=parent_ctx, kind=SpanKind.SERVER):
    ...
```

That's the entire secret behind distributed tracing.

---

## 2. Seeing W3C `traceparent` Live

Calling `curl -s http://localhost:8090/checkout` printed:

![Output of curl http://localhost:8090/checkout showing one shared trace_id and two W3C traceparent headers](./checkout-traceparent.jpg)

Look closely at the header format:

```text
00-0fed61d98b1bcdb8a8e685847677bcf4-a8c107f182430b44-01
│  │                                │                └─ flags (01 = sampled)
│  │                                └─ parent span ID (16 hex chars)
│  └─ trace ID (32 hex chars — identical across EVERY hop!)
└─ W3C version (00)
```

Both `fast` and `slow` came back from `demo-backend` carrying the **exact same `trace_id`**: `0fed61d98b1bcdb8a8e685847677bcf4`—with two different parent span IDs (`a8c107f182430b44` and `a2c12fda84e47e9d`).

---

## 3. The Waterfall Trace in Jaeger

Opening `http://localhost:16686/trace/0fed61d98b1bcdb8a8e685847677bcf4` stitched both services into one timeline:

![Jaeger waterfall trace showing 6 spans across gateway-service and demo-backend totaling 426.06ms with 401.93ms in simulate-db-query](./jaeger-waterfall.png)

In one glance:
- **Total request duration:** **`426.06ms`** across **2 services**, **depth 4**, **6 spans**.
- `HTTP GET /fast` took `19.17ms` (`2.34ms` inside `demo-backend`).
- `HTTP GET /slow` took `405.17ms` (`402.88ms` inside `demo-backend`)—and **`401.93ms`** of that was **`simulate-db-query`**.

In a 20-microservice architecture, that single view turns a 2-hour guessing game into a 10-second diagnosis.

---

## 4. What You Do Differently in Production (and AWS)

- **Auto-instrumentation:** in real Python/Java/Go apps, libraries like `opentelemetry-instrument` or the Java OpenTelemetry agent inject/extract `traceparent` automatically across HTTP, gRPC, Kafka, and DB drivers.
- **Sampling (`01` flag):** locally we sampled **100%** of requests. In high-traffic production, teams typically sample `1–10%` of normal requests plus **100% of errors and slow traces** (tail sampling in the OTel Collector).
- **AWS equivalents:**
  - OpenTelemetry SDK → **ADOT (AWS Distro for OpenTelemetry)** collector sidecar
  - Jaeger UI (`:16686`) → **AWS X-Ray**, **Grafana Tempo**, Datadog, or Honeycomb
  - Because **OpenTelemetry** is vendor-neutral, you can switch tracing backends just by changing one env var (`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`) without rewriting app code!

*(Publishing note for Medium: crop the top Chrome tab bar from `jaeger-waterfall.png` before uploading, and delete the `Alternate Titles:` block before publishing.)*

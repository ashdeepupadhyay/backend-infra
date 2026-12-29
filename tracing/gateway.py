import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from opentelemetry.trace import SpanKind
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from otel_setup import init_tracer

tracer = init_tracer(os.environ.get("OTEL_SERVICE_NAME", "gateway-service"))
propagator = TraceContextTextMapPropagator()
BACKEND_URL = os.environ.get("BACKEND_URL", "http://backend:8000")


def call_backend(path: str):
    url = f"{BACKEND_URL}{path}"
    with tracer.start_as_current_span(f"HTTP GET {path}", kind=SpanKind.CLIENT) as span:
        headers = {}
        # Inject W3C traceparent header so backend joins this exact trace
        propagator.inject(headers)
        span.set_attribute("http.url", url)
        span.set_attribute("http.traceparent", headers.get("traceparent", ""))

        req = Request(url, headers=headers)
        with urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            span.set_attribute("http.status_code", resp.status)
            return data, headers.get("traceparent", "")


class GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def do_GET(self):
        path = urlsplit(self.path).path

        if path == "/health":
            self._send_json(200, {"status": "ok", "service": "gateway"})
            return

        if path == "/checkout":
            with tracer.start_as_current_span(
                "gateway GET /checkout", kind=SpanKind.SERVER
            ) as span:
                trace_id = format(span.get_span_context().trace_id, "032x")
                span.set_attribute("http.method", "GET")
                span.set_attribute("http.target", path)

                fast_resp, tp_fast = call_backend("/fast")
                slow_resp, tp_slow = call_backend("/slow")

                self._send_json(
                    200,
                    {
                        "service": "gateway",
                        "trace_id": trace_id,
                        "traceparent_fast": tp_fast,
                        "traceparent_slow": tp_slow,
                        "fast": fast_resp,
                        "slow": slow_resp,
                    },
                )
            return

        self._send_json(404, {"error": "not found"})

    def _send_json(self, status_code, payload):
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), GatewayHandler)
    print(f"gateway listening on :{port} -> {BACKEND_URL}")
    server.serve_forever()


if __name__ == "__main__":
    main()

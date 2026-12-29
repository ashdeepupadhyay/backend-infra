import json
import os
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from opentelemetry.trace import SpanKind
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from otel_setup import init_tracer

tracer = init_tracer(os.environ.get("OTEL_SERVICE_NAME", "demo-backend"))
propagator = TraceContextTextMapPropagator()
SLOW_DELAY_SEC = float(os.environ.get("SLOW_DELAY_SEC", "0.4"))
HOSTNAME = socket.gethostname()


class BackendHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def do_GET(self):
        path = urlsplit(self.path).path

        # Extract W3C traceparent header sent by gateway-service
        carrier = {k.lower(): v for k, v in self.headers.items()}
        parent_ctx = propagator.extract(carrier=carrier)

        with tracer.start_as_current_span(
            f"backend GET {path}",
            context=parent_ctx,
            kind=SpanKind.SERVER,
        ) as span:
            span.set_attribute("http.method", "GET")
            span.set_attribute("http.target", path)
            span.set_attribute("server.host", HOSTNAME)
            trace_id = format(span.get_span_context().trace_id, "032x")

            if path == "/health":
                self._send_json(200, {"status": "ok", "host": HOSTNAME})
            elif path == "/fast":
                self._send_json(
                    200,
                    {"endpoint": "fast", "host": HOSTNAME, "trace_id": trace_id},
                )
            elif path == "/slow":
                with tracer.start_as_current_span("simulate-db-query") as child:
                    child.set_attribute("db.system", "simulated")
                    child.set_attribute("delay.seconds", SLOW_DELAY_SEC)
                    time.sleep(SLOW_DELAY_SEC)
                self._send_json(
                    200,
                    {"endpoint": "slow", "host": HOSTNAME, "trace_id": trace_id},
                )
            else:
                self._send_json(404, {"error": "not found"})

    def _send_json(self, status_code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), BackendHandler)
    print(f"backend listening on :{port} (slow_delay_sec={SLOW_DELAY_SEC})")
    server.serve_forever()


if __name__ == "__main__":
    main()

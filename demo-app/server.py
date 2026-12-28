import json
import os
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class DemoServer(ThreadingHTTPServer):
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, server_address, slow_delay_sec=2.0):
        self.slow_delay_sec = slow_delay_sec
        self.hostname = socket.gethostname()
        super().__init__(server_address, DemoHandler)


class DemoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Prevent Nagle + Delayed-ACK ~40ms stall on keep-alive sockets when headers
    # and JSON body are sent in separate writes
    disable_nagle_algorithm = True

    def do_GET(self):
        path = urlsplit(self.path).path

        if path == "/health":
            self._send_json(200, {"status": "ok", "host": self.server.hostname})
        elif path == "/fast":
            self._send_json(200, {"endpoint": "fast", "host": self.server.hostname})
        elif path == "/slow":
            time.sleep(self.server.slow_delay_sec)
            self._send_json(200, {"endpoint": "slow", "host": self.server.hostname})
        else:
            self._send_json(404, {"error": "not found"})

    def _send_json(self, status_code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def create_server(host="0.0.0.0", port=None, slow_delay_sec=None):
    if port is None:
        port = int(os.environ.get("PORT", "8000"))
    if slow_delay_sec is None:
        slow_delay_sec = float(os.environ.get("SLOW_DELAY_SEC", "2.0"))
    return DemoServer((host, port), slow_delay_sec=slow_delay_sec)


def main():
    server = create_server()
    host, port = server.server_address
    print(
        f"Listening on http://{host}:{port} "
        f"(slow_delay_sec={server.slow_delay_sec})"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

import json
import os
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from server import create_server


class TestDemoServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["SLOW_DELAY_SEC"] = "0.1"
        cls.server = create_server(host="127.0.0.1", port=0)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def _get_json(self, path):
        with urlopen(f"{self.base_url}{path}", timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_health(self):
        status, data = self._get_json("/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["host"])

    def test_fast(self):
        status, data = self._get_json("/fast")
        self.assertEqual(status, 200)
        self.assertEqual(data["endpoint"], "fast")
        self.assertTrue(data["host"])

    def test_slow(self):
        start = time.monotonic()
        status, data = self._get_json("/slow")
        elapsed = time.monotonic() - start

        self.assertEqual(status, 200)
        self.assertEqual(data["endpoint"], "slow")
        self.assertTrue(data["host"])
        self.assertGreaterEqual(elapsed, 0.1)

    def test_not_found(self):
        with self.assertRaises(HTTPError) as ctx:
            urlopen(f"{self.base_url}/does-not-exist", timeout=5)

        with ctx.exception as err:
            self.assertEqual(err.code, 404)
            data = json.loads(err.read().decode("utf-8"))
            self.assertEqual(data, {"error": "not found"})


if __name__ == "__main__":
    unittest.main()

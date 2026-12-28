"""Serve the bench page with fake hardware, to look at it on a laptop.

    python3 tests/factory/preview.py 7999
"""
import http.server
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "..", "src"), HERE]
from rackhud import factory  # noqa: E402
from test_factory import App  # noqa: E402

WEB = os.path.join(HERE, "..", "..", "src", "web")
FACTS = {
    "/proc/device-tree/model": b"Raspberry Pi 5 Model B Rev 1.1\0",
    "/proc/device-tree/serial-number": b"00000000a1b2c3d4\0",
    "/proc/device-tree/chosen/power/max_current": (3000).to_bytes(4, "big"),
    "/proc/device-tree/chosen/power/usb_max_current_enable": (0).to_bytes(4, "big"),
    "/sys/class/net/eth0/speed": b"1000\n",
    "/sys/class/net/eth0/carrier": b"1\n",
}
real_read = factory._read
factory._read = lambda path, default=None: FACTS.get(path) or real_read(path, default)
factory.throttled = lambda: 0
factory.supply_volts = lambda: 5.06
factory.temperature = lambda: 57.3

app = App(tempfile.mkdtemp())
app.panel.st = {"connected": True, "firmware": None, "version": None, "bundled": "0.1.0", "busy": None}
bench = factory.Factory(app)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def log_message(self, *a):
        pass

    def answer(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/factory":
            return self.answer(bench.status())
        super().do_GET()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        try:
            self.answer(bench.action(body) if self.path == "/api/factory" else {"ok": True})
        except ValueError as e:
            self.answer({"error": str(e)}, 400)


http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()

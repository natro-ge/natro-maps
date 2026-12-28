"""The relay in Georgia (deploy/bus-relay.py): what it passes on, and what it won't."""
import importlib.util
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from natro_maps.bus_api import Broken
from natro_maps.buses import TBILISI_CITY, Buses

FILE = Path(__file__).parent.parent / "deploy" / "bus-relay.py"
spec = importlib.util.spec_from_file_location("bus_relay", FILE)
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)


@pytest.fixture
def served():
    asked, running = [], []

    class City(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.path, self.headers["X-api-key"]))
            status = 302 if "away" in self.path else 400 if "wrong" in self.path else 200
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/pis-gateway/api/elsewhere")
            self.send_header("Content-Length", "4")
            self.end_headers()
            self.wfile.write(b"[37]")

        def log_message(self, *_):
            pass

    def serve(handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        running.append(server)
        return f"http://127.0.0.1:{server.server_port}"
    site = serve(City)

    def start(allowed="127.0.0.1"):
        return serve(type("Relay", (relay.Relay,), {"site": site, "allowed": allowed}))
    yield start, asked
    for server in running:
        server.shutdown()
        server.server_close()


def test_the_program_asks_through_it(served, monkeypatch):
    start, asked = served
    monkeypatch.setenv("TBILISI_BUS_KEY", "secret")
    monkeypatch.setenv("TBILISI_BUS_URL", start() + "/pis-gateway/api")
    api = Buses.from_env(TBILISI_CITY).api
    assert api.get("/v3/routes", modes="BUS") == [37]
    assert asked == [("/pis-gateway/api/v3/routes?modes=BUS", "secret")]
    api.last = -10
    with pytest.raises(Broken):
        api.get("/wrong")


def test_it_passes_nothing_else_on(served):
    start, asked = served
    url = start()
    assert httpx.get(url + "/other").status_code == 404
    assert httpx.post(url + "/pis-gateway/api/v3/routes").status_code == 501
    assert httpx.get(start(allowed="100.64.0.1") + "/pis-gateway/api/v3/routes").status_code == 404
    assert not asked
    assert httpx.get(url + "/pis-gateway/api/away").status_code == 302 and len(asked) == 1  # not followed

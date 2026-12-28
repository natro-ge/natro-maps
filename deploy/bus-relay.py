#!/usr/bin/env python3
"""Passes the server's questions on to Tbilisi's bus server, from a device in Georgia: that server refuses addresses
abroad. It runs on the device, needs nothing but Python, and answers one computer on the Tailscale network only.

    python3 bus-relay.py <this device's Tailscale address> <the server's Tailscale address>

It can reach nothing else: only GET, only under /pis-gateway/api/ of that one site. The key stays on the server and comes
with each question; it's neither kept nor logged here.
"""
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SITE, UNDER, PORT = "https://transit.ttc.com.ge", "/pis-gateway/api/", 8095
TIMEOUT = 7  # seconds: the server waits 8


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """The key goes to that site and no further."""

    def redirect_request(self, *_):
        return None


class Relay(BaseHTTPRequestHandler):
    site, allowed, timeout = SITE, "", 15
    opener = urllib.request.build_opener(NoRedirects)

    def do_GET(self):
        if self.client_address[0] != self.allowed or not self.path.startswith(UNDER) or ".." in self.path:
            return self.say(404, b"")
        sent = {name: self.headers[name] for name in ("X-api-key", "User-Agent", "Accept") if self.headers[name]}
        try:
            with self.opener.open(urllib.request.Request(self.site + self.path, headers=sent), timeout=TIMEOUT) as answer:
                self.say(answer.status, answer.read(), answer.headers)
        except urllib.error.HTTPError as e:
            self.say(e.code, e.read(), e.headers)
        except OSError:
            self.say(504, b"")

    def say(self, status, body, headers=None):
        self.send_response(status)
        for name in ("Content-Type", "Retry-After"):
            if headers and headers[name]:
                self.send_header(name, headers[name])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        """Nothing: a question every few seconds would fill the log."""


if __name__ == "__main__":
    here, Relay.allowed = sys.argv[1:]
    print(f"Passing on what {Relay.allowed} asks, at {here}:{PORT}", flush=True)
    ThreadingHTTPServer((here, PORT), Relay).serve_forever()

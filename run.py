"""Run with Python 3.10+ on a laptop, or as the Beacon Compose service."""
import argparse
import json
import logging
import os
import signal
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from beacon.metrics import exposition
from beacon.monitor import Lab, Monitor
from beacon.store import Store
from beacon.tickets import ServiceFlow

ROOT = Path(__file__).resolve().parent


def handler_for(monitor):
    static = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
              "/app.js": ("app.js", "text/javascript")}

    class Dashboard(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data, mime="application/json"):
            body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode() if mime == "application/json" else data
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; object-src 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path in static:
                file, mime = static[path]
                self.send(200, (ROOT / "web" / file).read_bytes(), mime)
            elif path in ("/api/state", "/metrics", "/healthz"):
                try:
                    data = monitor.snapshot()
                except Exception:
                    self.send(503, {"error": "Database unavailable"})
                    return
                if path == "/metrics":
                    self.send(200, exposition(data).encode(), "text/plain; version=0.0.4")
                elif path == "/healthz":
                    fresh = all(s["state"] != "stale" for s in data["services"])
                    self.send(200 if fresh else 503, {"fresh": fresh})
                else:
                    self.send(200, data)
            else:
                self.send(404, {"error": "Not found"})

        def do_POST(self):
            if self.headers.get("X-Beacon-Lab") != "1":
                self.send(403, {"error": "Missing lab header"})
                return
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + self.headers.get("Host", ""):
                self.send(403, {"error": "Cross-origin control disabled"})
                return
            parts = self.path.strip("/").split("/")
            if len(parts) != 4 or parts[:2] != ["api", "lab"] or parts[2] in monitor.external:
                self.send(404, {"error": "Unknown fixture"})
                return
            try:
                monitor.lab.control(*parts[2:])
            except ValueError:
                self.send(400, {"error": "Unknown action or service"})
                return
            self.send(200, monitor.lab.status(parts[2]))

    return Dashboard


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=int(os.getenv("PORT", "8787")))
    ap.add_argument("--interval", type=float, default=float(os.getenv("INTERVAL", "2")))
    ap.add_argument("--db", default=str(ROOT / "data" / "beacon.db"))
    ap.add_argument("--open", action="store_true", help="Open the live dashboard")
    args = ap.parse_args()
    if not 0.5 <= args.interval <= 60:
        ap.error("Interval must be between 0.5 and 60 seconds")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    url = os.getenv("SERVICEFLOW_URL")
    store = Store.from_env(args.db, bool(url))
    lab = Lab(args.interval)
    monitor = Monitor(store, args.interval, lab)
    host = "0.0.0.0" if os.getenv("BEACON_CONTAINER") == "1" else "127.0.0.1"
    http = ThreadingHTTPServer((host, args.port), handler_for(monitor))
    address = f"http://127.0.0.1:{http.server_port}/"
    stop = threading.Event()
    for signo in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signo, lambda *_: stop.set())
    lab.start()
    workers = [threading.Thread(target=monitor.run, args=(stop,), daemon=True),
               threading.Thread(target=http.serve_forever, daemon=True)]
    if url:
        workers.append(threading.Thread(target=ServiceFlow(url).work, args=(store, stop), daemon=True))
    for worker in workers:
        worker.start()
    print(f"Beacon  {address}  {store.kind}  {'ServiceFlow' if url else 'local tickets'}", flush=True)
    try:
        if args.open:
            webbrowser.open(address)
        while not stop.wait(1):
            pass
    finally:
        stop.set()
        http.shutdown()
        http.server_close()
        lab.close()
        for worker in workers:
            worker.join(10)
        store.close()


if __name__ == "__main__":
    main()

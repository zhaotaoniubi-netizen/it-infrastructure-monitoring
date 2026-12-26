"""Run an isolated HTTP fixture and a periodic three-target probe loop."""
import json
import logging
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from .metrics import Resources

NAMES = {"dispatch": "Dispatch API", "telemetry": "Telemetry ingest", "routing": "Route planner"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def probe(url, timeout):
    client = build_opener(ProxyHandler({}), NoRedirect())
    start = time.monotonic()
    try:
        with client.open(url, timeout=timeout) as reply:
            code = reply.status
    except HTTPError as e:
        code = e.code
        e.close()
    except (OSError, HTTPException, ValueError):
        code = 0
    return code, (time.monotonic() - start) * 1000, time.time()


class Lab:
    """A fixture route can only change its own status. No host commands are run."""
    def __init__(self, interval):
        self.until = {k: 0 for k in NAMES}
        self.lock = threading.Lock()
        self.interval = interval
        lab = self

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                name = self.path.split("/")[-1]
                if name not in NAMES:
                    self.send_error(404)
                    return
                # Small, deterministic response workloads make the lab trends readable.
                i = list(NAMES).index(name)
                delay = (25 + 16*i + 8*math.sin(time.monotonic()*0.43 + i*2)) / 1000
                time.sleep(delay)
                code = 503 if lab.status(name)["mode"] != "normal" else 200
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        self.urls = {name: f"http://127.0.0.1:{self.server.server_port}/health/{name}" for name in NAMES}

    def status(self, name):
        with self.lock:
            t = self.until[name]
        active = t > time.monotonic()
        return dict(mode="manual" if t == -1 else ("drill" if active else "normal"),
                    left=max(0, math.ceil(t - time.monotonic())))

    def control(self, name, action):
        if name not in self.urls or action not in ("drill", "fail", "restore"):
            raise ValueError
        with self.lock:
            self.until[name] = {"drill": time.monotonic() + 6 * self.interval,
                                "fail": -1, "restore": 0}[action]

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Monitor:
    def __init__(self, store, interval, lab):
        self.store = store
        self.interval = interval
        self.lab = lab
        self.resources = Resources()
        self.started = time.time()
        self.urls = dict(self.lab.urls)
        # An administrator can override a fixture with a known, owned endpoint.
        overrides = json.loads(os.getenv("BEACON_ENDPOINTS", "{}"))
        for key, url in overrides.items():
            parts = urlsplit(url)
            if key not in NAMES or parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
                raise ValueError("Invalid endpoint. Use an existing service key and an HTTP(S) URL.")
            self.urls[key] = url
        self.external = set(overrides)

    def snapshot(self):
        data = self.store.snapshot(NAMES, self.interval)
        for item in data["services"]:
            name = item["name"]
            item["lab"] = None if name in self.external else self.lab.status(name)
        data.update(resources=self.resources.data, started=self.started)
        return data

    def run(self, stop):
        prune_at = 0
        with ThreadPoolExecutor(max_workers=len(self.urls)) as pool:
            while not stop.is_set():
                start = time.monotonic()
                try:
                    jobs = {k: pool.submit(probe, url, min(3, self.interval*0.8))
                            for k, url in self.urls.items()}
                    for name, job in jobs.items():
                        code, ms, ts = job.result()
                        result = self.store.record(name, code, ms, ts, self.interval)
                        if result:
                            logging.info("%s %s %s", name, *result)
                    self.resources.collect()
                    if time.time() >= prune_at:
                        self.store.prune(time.time() - 86400)
                        prune_at = time.time() + 1800
                except Exception:
                    logging.exception("Probe cycle failed")
                stop.wait(max(0, self.interval - (time.monotonic() - start)))

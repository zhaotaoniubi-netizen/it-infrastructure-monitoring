"""Capture a real drill into a self-contained local HTML replay. No network dependencies."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def capture(samples):
    environment = {k: v for k, v in os.environ.items() if not k.startswith(
        ("BEACON_", "MYSQL_", "SERVICEFLOW_", "PORT", "INTERVAL"))}
    with tempfile.TemporaryDirectory() as folder:
        proc = subprocess.Popen([sys.executable, str(ROOT/"run.py"), "--db", folder+"/demo.db",
                                 "--port", "0"], cwd=ROOT, env=environment, stdout=subprocess.PIPE, text=True)
        try:
            base = proc.stdout.readline().split()[1]
            def request(route, post=False):
                req = Request(base + route, headers={"X-Beacon-Lab": "1"},
                              method="POST" if post else "GET")
                with urlopen(req, timeout=4) as resp:
                    return json.load(resp)
            print("Collecting probe data", flush=True)
            for _ in range(135):
                snap = request("api/state")
                if min(len(s["history"]) for s in snap["services"]) >= samples:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("No samples")
            frames = [snap]
            request("api/lab/dispatch/drill", True)
            for _ in range(21):
                frames.append(request("api/state"))
                time.sleep(1)
            states = {frame["services"][0]["state"] for frame in frames}
            assert states == {"up", "suspect", "down", "recovering"}, states
            assert frames[-1]["stats"]["resolved"] == frames[-1]["stats"]["total"] == 1
            print("Recorded", states, frames[-1]["stats"])
            return frames
        finally:
            proc.terminate()
            proc.wait(timeout=12)
            proc.stdout.close()


def render(frames, dest):
    web = ROOT / "web"
    html = (web/"index.html").read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="/style.css">',
                        '<style>' + (web/"style.css").read_text(encoding="utf-8") + '</style>')
    payload = json.dumps(frames, separators=(",", ":")).replace("<", r"\u003c")
    html = html.replace('<script src="/app.js"></script>',
                        '<script>window.DEMO=' + payload + ';</script>\n<script>' +
                        (web/"app.js").read_text(encoding="utf-8") + '</script>')
    dest.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--warmup", type=int, default=48, choices=range(1,61))
    ap.add_argument("--capture", type=Path, help="Write raw frames instead of a replay")
    ap.add_argument("--load", type=Path, help="Use previously captured frames")
    ap.add_argument("--output", type=Path, default=ROOT/"docs"/"Beacon_Demo.html")
    args = ap.parse_args()
    frames = json.loads(args.load.read_text(encoding="utf-8")) if args.load else capture(args.warmup)
    if args.capture:
        args.capture.write_text(json.dumps(frames), encoding="utf-8")
    else:
        render(frames, args.output)

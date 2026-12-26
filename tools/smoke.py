"""Verify an isolated run or, with --stack, the dedicated Beacon Compose lab."""
import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def get(url, headers=None, action=False):
    req = Request(url, headers=headers or {}, method="POST" if action else "GET")
    with urlopen(req, timeout=4) as response:
        return json.load(response)


def until(fn, seconds=25):
    deadline = time.monotonic() + seconds
    error = None
    while time.monotonic() < deadline:
        try:
            result = fn()
            if result:
                return result
        except (OSError, URLError, ValueError) as exc:
            error = exc
        time.sleep(0.25)
    raise TimeoutError(f"No expected result from {fn.__name__} in {seconds}s") from error


def check(base, stack):
    state = lambda: get(base + "api/state")
    until(lambda: get(base + "healthz")["fresh"], 90)
    initial = state()
    assert initial["database"] == ("MySQL" if stack else "SQLite")
    assert initial["integration"] == ("ServiceFlow" if stack else "Local")
    target = initial["services"][0]
    if not target["lab"] or target["state"] != "up" or target["lab"]["mode"] != "normal":
        raise RuntimeError("The local dispatch fixture must be healthy and idle")
    if stack:
        tickets = "http://127.0.0.1:8080/api/tickets"
        until(lambda: isinstance(get(tickets), list), 90)
        metric = "http://127.0.0.1:9090/api/v1/query?query=beacon_probe_success"
        until(lambda: len(get(metric)["data"]["result"])==3, 60)
        admin = dict(line.split("=", 1) for line in (ROOT/".env").read_text().splitlines()
                     if "=" in line)["GRAFANA_PASSWORD"]
        headers = {"Authorization": "Basic "+base64.b64encode(("admin:"+admin).encode()).decode()}
        board = "http://127.0.0.1:3000/api/dashboards/uid/beacon-lab"
        until(lambda: len(get(board,headers)["dashboard"]["panels"])==8, 60)
        print("MySQL, ServiceFlow API, Prometheus scrape and Grafana dashboard available")
    get(base+"api/lab/dispatch/drill", {"X-Beacon-Lab":"1"}, True)
    active = until(lambda: state()["services"][0]["incident"])
    print("Opened", active)
    def finished():
        result = state()
        record = next((r for r in result["incidents"] if r["code"] == active), None)
        return result if record and record["closed"] and record["delivery"] != "pending" else None
    done = until(finished, 75)
    assert done["stats"]["total"] == initial["stats"]["total"]+1
    assert done["stats"]["resolved"] == initial["stats"]["resolved"]+1
    rec = next(r for r in done["incidents"] if r["code"] == active)
    assert rec["http_code"] == 503
    assert all(s["state"]=="up" for s in done["services"])
    if stack:
        matched = [v for v in get(tickets) if active in v["description"]]
        assert len(matched)==1 and matched[0]["id"]==rec["ticket"] and matched[0]["status"]=="CLOSED"
        events = get(tickets+"/"+str(rec["ticket"])+"/activities")
        assert len(events)>=2
        print("Remote closure and audit trail verified")
    print("PASS. One dispatch incident closed after %.2f s" % (rec["closed"] - rec["opened"]))


def isolated():
    with tempfile.TemporaryDirectory() as folder:
        env={k:v for k,v in os.environ.items() if not k.startswith(
            ("BEACON_", "MYSQL_", "SERVICEFLOW_", "INTERVAL", "PORT"))}
        proc = subprocess.Popen([sys.executable, str(ROOT/"run.py"), "--db",folder+"/smoke.db",
                                 "--interval","0.7","--port","0"], cwd=ROOT,
                                env=env, stdout=subprocess.PIPE, text=True)
        try:
            check(proc.stdout.readline().split()[1], False)
        finally:
            proc.terminate()
            proc.wait(timeout=12)
            proc.stdout.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stack",action="store_true",help="Run a drill on the dedicated Compose lab")
    if cli.parse_args().stack:
        check("http://127.0.0.1:8787/",True)
    else:
        isolated()

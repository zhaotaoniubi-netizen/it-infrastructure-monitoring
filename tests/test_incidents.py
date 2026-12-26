import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch

from beacon.store import Store
from beacon.monitor import Lab, Monitor, probe
from beacon.metrics import exposition
from beacon.tickets import ServiceFlow
from run import handler_for

SERVICES = {"dispatch": "Dispatch", "routing": "Route planner"}


class LabCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        self.db = Store(self.path, remote=getattr(self, "remote", False))
        self.addCleanup(lambda: self.db.close())
        self.ts = 100

    def push(self, *codes, service="dispatch"):
        results = []
        for code in codes:
            self.ts += 2
            changed = self.db.record(service, code, 18, self.ts, 2)
            if changed:
                results.append(changed[0])
        return results

    def read(self):
        return self.db.snapshot(SERVICES, 2, self.ts)

    def server(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"


class IncidentTests(LabCase):
    def test_transient_failure_opens_nothing(self):
        self.assertEqual(self.push(503, 503, 200, 503, 200), [])
        self.assertEqual(self.read()["stats"]["total"], 0)

    def test_third_failure_opens_once_and_persists(self):
        self.assertEqual(self.push(503, 503), [])
        self.assertEqual(self.read()["services"][0]["state"], "suspect")
        self.assertEqual(self.push(503, 503, 503), ["OPEN"])
        code = self.read()["incidents"][0]["code"]
        self.db.close()
        self.db = Store(self.path)
        self.assertEqual(self.push(503, 503), [])
        self.assertEqual(self.read()["incidents"][0]["code"], code)

    def test_healthy_streak_must_be_consecutive(self):
        self.push(0, 0, 0, 200)
        self.assertEqual(self.read()["services"][0]["state"], "recovering")
        self.assertEqual(self.push(503, 200, 204), ["CLOSED"])
        self.assertEqual(self.read()["stats"]["mttr"], 8)

    def test_separate_outages_have_distinct_codes(self):
        self.push(503, 503, 503, 200, 200, 503, 503, 503)
        a, b = self.read()["incidents"]
        self.assertNotEqual(a["code"], b["code"])
        self.assertIsNone(a["closed"])

    def test_parallel_failures_are_independent(self):
        self.push(503, 503, 503)
        self.push(500, 500, 500, service="routing")
        self.push(200, 200)
        snap = self.read()
        self.assertEqual(snap["stats"]["total"], 2)
        self.assertEqual(snap["stats"]["resolved"], 1)
        self.assertEqual(snap["incidents"][0]["service"], "routing")

    def test_stale_samples_do_not_trigger_false_incidents(self):
        self.push(503, 503)
        self.ts += 80
        self.assertEqual(self.read()["services"][0]["state"], "stale")
        self.assertEqual(self.push(503, 503), [])
        self.assertEqual(self.push(503), ["OPEN"])

    def test_metadata_survives_retention_pruning(self):
        self.push(503, 503, 503, 200, 200)
        self.db.prune(10000)
        self.assertEqual(self.read()["stats"]["resolved"], 1)
        self.assertFalse(self.read()["services"][0]["history"])

    def test_mttr_excludes_unresolved_incidents(self):
        self.push(503, 503, 503, 200, 200, 503, 503, 503, 503, 200, 200, 503, 503, 503)
        self.assertEqual(self.read()["stats"]["mttr"], 5.0)

    def test_last_sixty_samples(self):
        self.push(*([200]*68))
        self.assertEqual(len(self.read()["services"][0]["history"]), 60)

    def test_prometheus_format_and_no_incident_ids_in_labels(self):
        self.push(503, 503, 503)
        state = self.read()
        state['resources'] = {'disk': 4.0}
        metrics = exposition(state)
        self.assertIn('beacon_probe_success{service="dispatch"} 0\n', metrics)
        self.assertIn('beacon_open_incidents 1\n', metrics)
        self.assertNotIn("INC-", metrics)
        self.assertIn("beacon_disk_percent 4.0", metrics)


class WebTests(LabCase):
    def setUp(self):
        super().setUp()
        self.lab = Lab(2)
        self.lab.start()
        self.addCleanup(self.lab.close)
        with patch.dict("os.environ", {"BEACON_ENDPOINTS": '{"routing":"http://127.0.0.1:12345/health"}'}):
            self.monitor = Monitor(self.db, 2, self.lab)
        self.base = self.server(handler_for(self.monitor))

    def post(self, path, headers=None):
        with urlopen(Request(self.base + path, method="POST", headers=headers or {}), timeout=2) as r:
            return json.load(r)

    def test_controls_only_affect_own_fixture(self):
        self.post("/api/lab/dispatch/fail", {"X-Beacon-Lab":"1"})
        self.assertEqual(probe(self.lab.urls["dispatch"], 1)[0], 503)
        self.assertEqual(probe(self.lab.urls["routing"], 1)[0], 200)
        self.post("/api/lab/dispatch/restore", {"X-Beacon-Lab":"1"})
        self.assertEqual(probe(self.lab.urls["dispatch"], 1)[0], 200)

    def test_untrusted_requests_blocked(self):
        for headers in [{}, {"X-Beacon-Lab":"1", "Origin":"https://example.org"}]:
            with self.assertRaises(HTTPError) as caught:
                self.post("/api/lab/dispatch/fail", headers)
            self.assertEqual(caught.exception.code, 403)

    def test_configured_endpoint_has_no_drill_control(self):
        with self.assertRaises(HTTPError) as caught:
            self.post("/api/lab/routing/fail", {"X-Beacon-Lab":"1"})
        self.assertEqual(caught.exception.code, 404)

    def test_dashboard_and_scrape_endpoints(self):
        for path, marker in [("/", "Beacon"), ("/api/state", "dispatch"),
                             ("/metrics", "beacon_open_incidents"), ("/app.js", "refresh")]:
            with urlopen(self.base+path, timeout=2) as r:
                self.assertIn(marker, r.read().decode())


class TicketTests(LabCase):
    remote = True

    def setUp(self):
        super().setUp()
        self.tickets = []
        self.outage = False
        self.drop_response = False
        self.reject_updates = False
        self.updates = []
        state = self

        class API(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def result(self, value, status=200):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if state.outage:
                    return self.result({}, 503)
                if self.path == "/api/tickets":
                    self.result(state.tickets)
                elif self.path == "/api/tickets/1":
                    self.result(state.tickets[0])
                else:
                    self.result({}, 404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path != "/api/tickets" or not body.get("requester") or body["status"] != "NEW":
                    return self.result({}, 400)
                body["id"] = len(state.tickets) + 1
                state.tickets.append(body)
                self.result(body, 503 if state.drop_response else 201)

            def do_PUT(self):
                if state.reject_updates or self.headers.get("X-User-Role") != "IT_SUPPORT":
                    return self.result({}, 403)
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                keys = {"status", "description", "category", "title", "priority", "assignee", "requester"}
                if set(body) != keys or self.path != "/api/tickets/1":
                    return self.result({}, 400)
                state.updates.append(body)
                state.tickets[0].update(body)
                self.result(state.tickets[0])

        self.api = ServiceFlow(self.server(API))
        self.push(503, 503, 503)

    def test_serviceflow_create_and_close_preserves_human_fields(self):
        self.api.sync_one(self.db, self.ts)
        self.tickets[0].update(priority="CRITICAL", assignee="Ops", status="ASSIGNED")
        self.push(200, 200)
        self.api.sync_one(self.db, self.ts)
        self.assertEqual(self.tickets[0]["status"], "CLOSED")
        self.assertEqual(self.tickets[0]["assignee"], "Ops")
        self.assertEqual(self.tickets[0]["priority"], "CRITICAL")
        self.assertEqual(self.read()["stats"]["pending"], 0)
        self.assertFalse(self.api.sync_one(self.db, self.ts))

    def test_lost_post_response_is_reconciled(self):
        self.drop_response = True
        self.api.sync_one(self.db, self.ts)
        self.assertEqual(self.read()["stats"]["pending"], 1)
        self.drop_response = False
        self.assertFalse(self.api.sync_one(self.db, self.ts + 1))
        self.api.sync_one(self.db, self.ts + 3)
        self.assertEqual(len(self.tickets), 1)
        self.assertEqual(self.read()["stats"]["pending"], 0)

    def test_outbox_survives_restart_and_recovery_while_offline(self):
        self.outage = True
        self.api.sync_one(self.db, self.ts)
        self.push(200, 200)
        self.db.close()
        self.db = Store(self.path, True)
        self.outage = False
        self.api.sync_one(self.db, self.ts)
        self.assertEqual(self.tickets[0]["status"], "CLOSED")
        self.assertEqual(self.read()["stats"]["pending"], 0)

    def test_closed_while_create_request_in_flight(self):
        row = self.db.next_delivery(self.ts)
        self.push(200, 200)
        self.db.delivered(row["code"], self.api.deliver(row), False)
        self.assertEqual(self.read()["stats"]["pending"], 1)
        self.api.sync_one(self.db, self.ts)
        self.assertEqual(self.tickets[0]["status"], "CLOSED")

    def test_never_close_wrong_remote_ticket(self):
        self.api.sync_one(self.db, self.ts)
        self.tickets[0]["description"] = "Different manually created ticket"
        self.push(200, 200)
        self.api.sync_one(self.db, self.ts)
        self.assertEqual(self.updates, [])
        self.assertEqual(self.read()["stats"]["pending"], 1)

    def test_403_does_not_discard_a_pending_close(self):
        self.api.sync_one(self.db, self.ts)
        self.push(200, 200)
        self.reject_updates = True
        self.api.sync_one(self.db, self.ts)
        self.assertEqual(self.read()["incidents"][0]["last_error"], "HTTP 403")
        self.reject_updates = False
        self.api.sync_one(self.db, self.ts + 4)
        self.assertEqual(self.tickets[0]["status"], "CLOSED")

"""Outbox worker for the Spring Boot ServiceFlow API."""
import json
import logging
import threading
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


class ServiceFlow:
    def __init__(self, base):
        self.url = base.rstrip("/") + "/api/tickets"

    def request(self, method, suffix="", data=None):
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if method == "PUT":
            headers["X-User-Role"] = "IT_SUPPORT"
        req = Request(self.url + suffix, method=method, headers=headers,
                      data=json.dumps(data).encode() if data is not None else None)
        with urlopen(req, timeout=3) as stream:
            return json.load(stream)

    def deliver(self, row):
        key = "[beacon:" + row["code"] + "]"
        if row["ticket"] is None:
            # ServiceFlow has no idempotency header. Reconcile after a lost POST response.
            matches = [t for t in self.request("GET") if key in t["description"]]
            if len(matches) > 1:
                raise ValueError("Ambiguous remote reference")
            reason = f"HTTP {row['http_code']}" if row["http_code"] else "No HTTP response"
            ticket = matches[0] if matches else self.request("POST", data={
                "title": f"{row['service']} health check failed ({row['code']})",
                "description": f"{key}\n{reason} confirmed at {utc(row['opened'])}",
                "requester": "Beacon Monitor", "assignee": "", "status": "NEW",
                "category": "SOFTWARE", "priority": "HIGH"})
        else:
            ticket = self.request("GET", "/" + str(row["ticket"]))
        if key not in ticket["description"] or ticket["requester"] != "Beacon Monitor":
            raise ValueError("Ticket ownership changed")
        tid = int(ticket["id"])
        if row["ticket"] is not None and tid != row["ticket"]:
            raise ValueError("Unexpected ticket ID")
        if row["closed"] is not None and ticket["status"] != "CLOSED":
            body = {k: ticket[k] for k in ("title", "description", "requester", "assignee",
                                            "category", "priority")}
            body["status"] = "CLOSED"
            note = f"\nRecovery confirmed at {utc(row['closed'])}"
            if len(body["description"] + note) <= 2000:
                body["description"] += note
            closed = self.request("PUT", "/" + str(tid), body)
            if closed.get("status") != "CLOSED" or closed.get("id") != tid:
                raise ValueError("Unconfirmed close")
        return tid

    def sync_one(self, store, now=None):
        now = time.time() if now is None else now
        row = store.next_delivery(now)
        if not row:
            return False
        try:
            ticket = self.deliver(row)
        except Exception as exc:
            reason = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            logging.warning("Delivery deferred for %s (%s)", row["code"], reason)
            store.failed(row, reason, now)
        else:
            store.delivered(row["code"], ticket, row["closed"] is not None)
        return True

    def work(self, store, stop: threading.Event):
        while not stop.is_set():
            try:
                if not self.sync_one(store):
                    stop.wait(0.75)
            except Exception:
                logging.exception("Delivery queue unavailable")
                stop.wait(3)

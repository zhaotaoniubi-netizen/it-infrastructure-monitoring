"""Keep observations, incident state and the delivery queue in one database."""
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

FAIL = 3
PASS = 2
WINDOW = 60


def phase(history, incident, now, interval):
    """A missing sample period must not be treated as a successful check."""
    if not history or now - history[-1]["ts"] > interval * 3 + 1:
        return "stale"
    if incident:
        return "recovering" if history[-1]["ok"] else "down"
    return "up" if history[-1]["ok"] else "suspect"


class Store:
    def __init__(self, path, remote=False, mysql=None):
        self.remote = remote
        self.lock = threading.RLock()
        self.kind = "MySQL" if mysql else "SQLite"
        if mysql:
            import pymysql
            self.conn = pymysql.connect(**mysql, charset="utf8mb4", connect_timeout=5,
                                        read_timeout=5, write_timeout=5,
                                        cursorclass=pymysql.cursors.DictCursor)
        else:
            Path(path).parent.mkdir(exist_ok=True, parents=True)
            self.conn = sqlite3.connect(path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL")
        serial = "BIGINT PRIMARY KEY AUTO_INCREMENT" if mysql else "INTEGER PRIMARY KEY"
        with self.tx() as q:
            q(f"""CREATE TABLE IF NOT EXISTS observations (
                seq {serial}, service VARCHAR(64) NOT NULL, ts DOUBLE NOT NULL,
                ok INTEGER NOT NULL, http_code INTEGER NOT NULL, ms DOUBLE NOT NULL)""")
            q("""CREATE TABLE IF NOT EXISTS incidents (
                code VARCHAR(32) PRIMARY KEY, service VARCHAR(64) NOT NULL,
                active_key VARCHAR(64) UNIQUE, first_failure DOUBLE NOT NULL,
                opened DOUBLE NOT NULL, closed DOUBLE, http_code INTEGER NOT NULL,
                delivery VARCHAR(24) NOT NULL, ticket BIGINT,
                attempts INTEGER NOT NULL DEFAULT 0, retry_at DOUBLE NOT NULL DEFAULT 0,
                last_error VARCHAR(100))""")
            if mysql:
                found = q("SHOW INDEX FROM observations WHERE Key_name='obs_by_service'")
                if not found:
                    q("CREATE INDEX obs_by_service ON observations(service,seq)")
            else:
                q("CREATE INDEX IF NOT EXISTS obs_by_service ON observations(service,seq)")

    @classmethod
    def from_env(cls, path, remote):
        if not os.getenv("MYSQL_HOST"):
            return cls(path, remote)
        return cls(path, remote, dict(host=os.environ["MYSQL_HOST"],
                                     database=os.environ["MYSQL_DATABASE"],
                                     user=os.environ["MYSQL_USER"],
                                     password=os.environ["MYSQL_PASSWORD"]))

    @contextmanager
    def tx(self):
        with self.lock:
            if self.kind == "MySQL":
                self.conn.ping(reconnect=True)
            cur = self.conn.cursor()

            def q(sql, params=()):
                if self.kind == "MySQL":
                    sql = sql.replace("?", "%s")
                cur.execute(sql, params)
                return [dict(row) for row in cur.fetchall()] if cur.description else []
            try:
                yield q
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
            finally:
                cur.close()

    def close(self):
        with self.lock:
            self.conn.close()

    def record(self, service, http_code, ms, ts, interval):
        """One observation and its possible state change commit atomically."""
        ok = int(200 <= http_code < 300)
        with self.tx() as q:
            q("INSERT INTO observations(service,ts,ok,http_code,ms) VALUES(?,?,?,?,?)",
              (service, ts, ok, http_code, round(ms, 2)))
            open_rows = q("SELECT code FROM incidents WHERE active_key=?", (service,))
            if bool(open_rows) != bool(ok):
                return None
            n = PASS if ok else FAIL
            rows = q("""SELECT ts,ok FROM observations WHERE service=?
                        ORDER BY seq DESC LIMIT ?""", (service, n))
            if len(rows) != n or any(r["ok"] != ok for r in rows):
                return None
            if any(a["ts"] - b["ts"] > interval * 2 + 0.75
                   for a, b in zip(rows, rows[1:])):
                return None
            if not ok:
                code = "INC-" + uuid.uuid4().hex[:10].upper()
                q("""INSERT INTO incidents
                     (code,service,active_key,first_failure,opened,http_code,delivery)
                     VALUES(?,?,?,?,?,?,?)""", (code, service, service, rows[-1]["ts"],
                      ts, http_code, "pending" if self.remote else "local"))
                return "OPEN", code
            code = open_rows[0]["code"]
            q("""UPDATE incidents SET active_key=NULL, closed=?, retry_at=0,
                 delivery=CASE WHEN delivery='sent' THEN 'pending' ELSE delivery END
                 WHERE code=?""", (ts, code))
            return "CLOSED", code

    def prune(self, before):
        with self.tx() as q:
            q("DELETE FROM observations WHERE ts < ?", (before,))

    def next_delivery(self, now):
        with self.tx() as q:
            rows = q("""SELECT * FROM incidents WHERE delivery='pending' AND retry_at<=?
                        ORDER BY retry_at, opened, code LIMIT 1""", (now,))
            return rows[0] if rows else None

    def delivered(self, code, ticket, was_closed):
        # If the service recovered during POST, keep the close operation queued.
        with self.tx() as q:
            q("""UPDATE incidents SET ticket=?, attempts=0, retry_at=0, last_error=NULL,
                 delivery=CASE WHEN closed IS NOT NULL AND ?=0 THEN 'pending'
                               ELSE 'sent' END WHERE code=?""", (ticket, int(was_closed), code))

    def failed(self, row, reason, now):
        wait = min(60, 2 ** min(row["attempts"] + 1, 6))
        with self.tx() as q:
            q("""UPDATE incidents SET attempts=attempts+1,last_error=?,retry_at=?
                 WHERE code=?""", (reason[:100], now + wait, row["code"]))

    def snapshot(self, services, interval, now=None):
        now = time.time() if now is None else now
        with self.tx() as q:
            stats = q("""SELECT COUNT(*) AS total, COUNT(closed) AS resolved,
                         AVG(closed-opened) AS mttr,
                         COUNT(CASE WHEN delivery='pending' THEN 1 END) AS pending
                         FROM incidents""")[0]
            if stats["mttr"] is not None:
                stats["mttr"] = round(float(stats["mttr"]), 2)
            cases = q("""SELECT * FROM incidents ORDER BY
                          CASE WHEN closed IS NULL THEN 0 ELSE 1 END, opened DESC LIMIT 50""")
            result = []
            for name, label in services.items():
                hist = q("""SELECT ts,ok,http_code,ms FROM observations WHERE service=?
                            ORDER BY seq DESC LIMIT ?""", (name, WINDOW))[::-1]
                current = next((r["code"] for r in cases if r["active_key"] == name), None)
                streak = 0
                for i, sample in enumerate(reversed(hist)):
                    if sample["ok"] != hist[-1]["ok"]:
                        break
                    if i and hist[-i]["ts"] - sample["ts"] > interval * 2 + 0.75:
                        break
                    streak += 1
                result.append(dict(name=name, label=label, history=hist, streak=streak,
                                   state=phase(hist, current, now, interval), incident=current))
        return dict(ts=now, database=self.kind, interval=interval, services=result,
                    incidents=cases, stats=stats, fail=FAIL, recover=PASS, window=WINDOW,
                    integration="ServiceFlow" if self.remote else "Local")

"""Collect kernel resource counters and expose low-cardinality Prometheus gauges."""
import os
import shutil
from pathlib import Path

class Resources:
    def __init__(self):
        self.last = None
        self.data = {}

    def collect(self):
        disk = shutil.disk_usage(".")
        info = dict(disk=round(100 * disk.used / disk.total, 1), cpu=None, memory=None)
        try:
            if os.name == "nt":
                import ctypes as c
                buf = (c.c_uint64 * 8)()
                c.cast(buf, c.POINTER(c.c_uint32))[0] = c.sizeof(buf)
                if c.windll.kernel32.GlobalMemoryStatusEx(c.byref(buf)):
                    info["memory"] = c.cast(buf, c.POINTER(c.c_uint32))[1]
                values = [c.c_uint64() for _ in range(3)]
                if not c.windll.kernel32.GetSystemTimes(*(c.byref(x) for x in values)):
                    raise OSError
                idle, kernel, user = (v.value for v in values)
                total = kernel + user
            else:
                mem = {k: int(v.split()[0]) for k, v in
                       (line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())}
                info["memory"] = round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1)
                ticks = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
                total, idle = sum(ticks), ticks[3] + ticks[4]
            if self.last and total > self.last[0]:
                pct = 100 * (1 - (idle - self.last[1]) / (total - self.last[0]))
                info["cpu"] = round(max(0, min(100, pct)), 1)
            self.last = total, idle
        except (KeyError, ValueError, OSError, IndexError, AttributeError):
            pass
        self.data = info


def exposition(snapshot):
    lines = []

    def gauge(name, description, pairs):
        lines.extend([f"# HELP beacon_{name} {description}", f"# TYPE beacon_{name} gauge"])
        for label, value in pairs:
            if value is not None:
                lines.append("beacon_" + name + label + " " + str(value))

    services = snapshot["services"]
    for key, desc, fn in [
        ("probe_success", "Latest HTTP sample returned 2xx.", lambda r: r["ok"]),
        ("probe_duration_seconds", "Probe response time in seconds.", lambda r: round(r["ms"]/1000, 6)),
        ("last_probe_timestamp_seconds", "Latest observation time.", lambda r: r["ts"]),
    ]:
        gauge(key, desc, [('{' + f'service="{s["name"]}"' + '}', fn(s["history"][-1]))
                          for s in services if s["history"]])
    gauge("incident_open", "Confirmed open incident by service.",
          [('{' + f'service="{s["name"]}"' + '}', int(bool(s["incident"]))) for s in services])
    stats = snapshot["stats"]
    for key, desc, value in [
        ("open_incidents", "Open incidents.", stats["total"] - stats["resolved"]),
        ("delivery_pending", "Unsent ticket updates.", stats["pending"]),
        ("mttr_seconds", "Mean time from incident confirmation to confirmed recovery.", stats["mttr"]),
        ("check_interval_seconds", "Configured health check period.", snapshot["interval"])]:
        gauge(key, desc, [("", value)])
    for key, value in snapshot["resources"].items():
        gauge(key + "_percent", "Observed system usage in percent.", [("", value)])
    return "\n".join(lines) + "\n"

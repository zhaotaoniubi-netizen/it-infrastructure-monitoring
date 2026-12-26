# IT Infrastructure Monitoring & Automated Incident Management System

**Beacon** checks three local HTTP services every two seconds. It opens one incident after three consecutive failures, groups repeated failures into that ticket and closes it after two successful checks. An optional background worker synchronizes tickets with ServiceFlow.

[中文上手指南](START_HERE_CN.md) · [Recorded drill](docs/Beacon_Demo.html) · [Test evidence](docs/verification.md) · [Design notes / 设计说明](docs/design.md)

In the [recorded lab run](docs/verification.md), Dispatch API returned HTTP 503 for 12 seconds. **Six failed checks produced one ticket.** The dashboard below shows the service after recovery.

![Beacon dashboard after the drill, with six failed checks on Dispatch API, three healthy services and one closed incident](docs/dashboard.png)

## See a failure in 30 seconds

On GitHub, open [Beacon_Demo.html](docs/Beacon_Demo.html), choose **Download raw file** and open the saved file in a browser. A new tab starts in Chinese. Switch to English in the header. Use the timeline to inspect the third failed check, the open ticket and the two successful checks that close it. This file contains a recording and works offline.

To create a new event, use Python 3.10 or later. From a terminal, clone the repository and start the live lab. No pip packages or administrator privileges are needed for this mode.

```bash
git clone https://github.com/zhaotaoniubi-netizen/it-infrastructure-monitoring.git
cd it-infrastructure-monitoring
python run.py --open
```

Use `python3` on Linux or `py -3` on Windows if necessary. The Windows launcher is `start-windows.cmd`. Open [the dashboard](http://127.0.0.1:8787/) and choose **Run 12s drill**. Watch Dispatch API return 503. Click the incident ID to inspect the timeline. **Hold 503** and **Restore** give manual control. Stop the server with Ctrl+C. The default database persists at `data/beacon.db`. To start a separate run use `python run.py --db data/second.db --port 8788 --open`.

## What happens during a drill

The fixtures share a private HTTP server on an ephemeral loopback port. Each has an independent fault switch and a small simulated processing delay. The monitor performs genuine HTTP requests, measures the time to response headers and treats only 2xx as successful. The probe interval defaults to two seconds. The chart shows up to 60 observations for each service.

| Observation | Decision | Ticket effect |
| --- | --- | --- |
| One or two failures | Suspect | No incident yet |
| Three consecutive failures | Down | Open one local incident |
| More failures | Still down | Reuse its ID |
| One successful check | Recovering | Keep it open |
| A second consecutive success | Healthy | Close the incident and record recovery time |
| Probes stop arriving | Stale | Keep the last ticket state until checks resume |

An interrupted series resets the confirmation count. Open tickets survive restarts. SQLite or MySQL stores each observation and any resulting state change in one transaction. A unique, nullable service key prevents two open incidents for one service. Closed incidents release the key. The design assumes **one monitor process and one delivery worker** per database.

```mermaid
flowchart TB
  A[Local HTTP fixtures] --> B[Python probes]
  B --> C[Incident rules]
  C --> D[(SQLite or MySQL)]
  D --> E[Dashboard and metrics]
  D --> F[Delivery worker]
  F --> G[ServiceFlow API]
  E --> H[Prometheus]
  H --> I[Grafana]
```

## Choose a runtime

| Feature | Python on a laptop | Docker Compose |
| --- | --- | --- |
| HTTP probes, lab controls, dashboard, metrics | Built in | Built in |
| Incident history | SQLite | MySQL 8.4 |
| Ticket handling | Local by default | Local records plus ServiceFlow REST sync |
| Metrics storage | 24 hours of raw observations | Same plus 2 days of Prometheus data |
| Dashboard | Built-in console | Built-in console and provisioned Grafana dashboard |

### Run the optional five-service stack

Use Docker with Compose v2, Python 3.10+ and network access for the initial image, Maven and package downloads. Stop any previous local lab using port 8787 first. Run these commands in the directory containing `compose.yaml`.

```bash
python tools/configure.py
docker compose config --quiet
docker compose up -d --build
docker compose ps
python tools/smoke.py --stack
```

The configuration tool creates a private `.env` if one does not exist. Keep this file with the local volumes. The smoke test creates one synthetic incident and ticket in this dedicated lab. It checks MySQL selection, Prometheus scrape results, the Grafana dashboard, ServiceFlow ticket ID, final status and audit history. The full stack requires a working Docker host. See [verification scope](docs/verification.md).

| Address | What to inspect |
| --- | --- |
| [Beacon](http://127.0.0.1:8787/) | Start a drill, view service status, open an incident ID |
| [Metrics](http://127.0.0.1:8787/metrics) | Prometheus text exposition |
| [ServiceFlow tickets](http://127.0.0.1:8080/api/tickets) | REST records, one per incident |
| [Prometheus](http://127.0.0.1:9090/alerts) | Outage, missing monitor, stale sample and ticket backlog alerts |
| [Grafana](http://127.0.0.1:3000/d/beacon-lab) | Eight panels. Sign in as `admin` with `GRAFANA_PASSWORD` from the local `.env` |

Run `docker compose logs --tail=80 beacon serviceflow` to inspect delivery errors. Use `docker compose down` to stop the stack and keep data volumes. MySQL is internal only. Other published ports bind to loopback. The ServiceFlow backend uses its own H2 store. The existing frontend is optional and can be run separately.

### ServiceFlow contract

The new code in `beacon/tickets.py` targets [ServiceFlow](https://github.com/zhaotaoniubi-netizen/serviceflow-it-service-management). The optional build includes a separate MIT-licensed backend snapshot and its original tests. See [source attribution](deploy/serviceflow/NOTICE.md).

For a dedicated existing test backend, start the Python monitor with `SERVICEFLOW_URL=http://127.0.0.1:8080` in the environment and use a separate database, e.g. `--db data/integration.db`. This opt-in sends real create and close requests to that backend. Changing the backend requires a separate database to avoid mixing ticket references.

- The outbox worker scans for an exact incident marker before creating a ticket. It uses a single writer because ServiceFlow has no atomic create-if-absent API. Duplicate matches or an ownership mismatch block the write.
- A failed request leaves the update pending. The retry interval doubles from two to sixty seconds. The probe loop continues. When a service recovers before delivery, the worker catches up and closes the matching ticket.
- On close, the worker fetches the current record, preserves the assignee and priority, and sends the complete update with the demo role `IT_SUPPORT`. A remote edit between GET and PUT remains possible. Production deployments would need authenticated clients, version checks and server-side idempotency.
- The lab implements automated ticket lifecycle management. The timed drill deliberately restores the test fixture. It never restarts, repairs or powers off a real server.

### Data and limitations

- `GET /healthz` reports whether the monitor has fresh probes for all targets. A service outage by itself does not make the monitor unhealthy. `GET /api/state` returns the last 60 probes per service and up to 50 incident rows, with open incidents first. Historical counts and mean recovery time use the full incident table.
- The success percentage uses the displayed samples. MTTR is the average of confirmed closure time minus confirmed opening time for closed incidents. Timestamps are Unix seconds. Browser times use the viewer's time zone. ServiceFlow notes use UTC.
- CPU and memory come from Linux kernel counters or the Windows API. Disk usage refers to the working filesystem. Container counters can reflect the host or Docker VM. Unsupported metrics are omitted and marked with a dash.
- To replace one fixture with an HTTP health endpoint you administer, set `BEACON_ENDPOINTS` to a JSON object such as `{"routing":"http://127.0.0.1:9500/health"}`. Names are fixed to `dispatch`, `telemetry` and `routing`. Replaced targets have read-only monitoring. Use a separate database for a different target set. The probe skips redirects, uses no proxy, and does not accept URL configuration through the dashboard.
- The default fixtures use synthetic data on loopback. Keep this single-user lab on your own device. The control routes and demo ticket API are intended for local use.

## Repeat the checks

```bash
python -m unittest discover -s tests -v
python tools/smoke.py
python tools/record_demo.py --output docs/my_drill.html
```

The first command covers 20 automated tests with a local HTTP API simulator. Expected 403 and 503 warnings are deliberate. The second creates a temporary server, database and timed incident. The third records a fresh replay. Its default warm-up fills most of the chart and takes roughly two minutes. Use `--warmup 4` for a shorter recording.

The manual GitHub Actions workflow in `.github/workflows/verify.yml` adds Compose and Prometheus checks on a Docker-capable runner. It does not deploy the project.

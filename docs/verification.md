# Verification record

This record covers the local lab and its test doubles. The bundled replay was captured from the running application on 26 December 2026. It contains only synthetic service names and lab observations.

## Recorded incident

| Property | Observation |
| --- | --- |
| Local incident | INC-DB8E433455 |
| Target | Dispatch API on loopback |
| Sampling interval | 2 seconds |
| Fault | HTTP 503 for a scheduled 12 seconds |
| Failed checks in the captured outage | 6 |
| Opened | After the third consecutive failure |
| Number of local tickets | 1 |
| Closed | After two consecutive 2xx responses |
| First failed probe to confirmation | 3.99 seconds |
| Confirmation to closure | 10.01 seconds |
| Storage | SQLite |
| Ticket destination | Local |

These are sample timings from the included recording. They do not measure production performance. The recording contains one closed incident, so the mean shown at the end is its own duration.

## What was exercised

- The Python test suite passed 20 tests. Ten cover the state machine, persistence, retention and metrics. Four cover HTTP routes and controls. Six use a local HTTP test server that implements the relevant ServiceFlow request and response contract. See [the suite](../tests/test_incidents.py).
- A separate local smoke test started a temporary monitor, injected a timed 503, observed the incident and confirmed closure.
- An embedded browser exercised the live timed drill on Dispatch API and manual failure and restoration on Route planner. Each closed one local ticket. The offline replay was checked in English and Chinese, including its timeline, incident detail and status filter.
- Static checks covered the Compose schema, YAML/JSON files, provisioned data source, dashboard panel queries, alert metric names, and the included backend source against the referenced Git snapshot.

## What still needs a Docker host

The five-service stack was not run during preparation. The new adapter was tested against a local API simulator. The Spring Boot backend, its original Maven tests, MySQL, Prometheus rule evaluation and Grafana runtime still require end-to-end validation. On a Docker host, run the commands in the [README](../README.md) and then `python tools/smoke.py --stack`. A passing run verifies one closed remote ticket as well as the local incident.

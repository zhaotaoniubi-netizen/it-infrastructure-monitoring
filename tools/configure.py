"""Generate private Compose credentials once. Never commit .env."""
import os
import secrets
from pathlib import Path

env = Path(__file__).resolve().parents[1]/".env"
try:
    with os.fdopen(os.open(env, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        for name in ("MYSQL_ROOT_PASSWORD", "MYSQL_PASSWORD", "TICKETS_PASSWORD", "GRAFANA_PASSWORD"):
            print(name+"="+secrets.token_hex(24), file=stream)
    print("Generated local credentials. Keep .env private. Grafana user: admin")
except FileExistsError:
    print("Keeping existing .env. Grafana user: admin")

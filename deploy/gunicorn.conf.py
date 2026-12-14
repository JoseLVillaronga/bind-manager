"""Configuración de Gunicorn para la GUI de bind-manager.

WHEN se ejecuta `gunicorn -c deploy/gunicorn.conf.py wsgi:app` desde la raíz
THEN Gunicorn escucha en APP_BIND_HOST:APP_PORT y usa worker gthread.

Precondiciones:
- `.env` presente en la raíz o variables exportadas por systemd.
- Dependencias instaladas en el intérprete que lanza Gunicorn.
"""

import os
import sys
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

load_dotenv(ROOT / ".env")

bind_host = os.getenv("APP_BIND_HOST", "0.0.0.0")
bind_port_raw = os.getenv("APP_PORT", "8080")

# Diagnóstico: una variable exportada en la shell gana a .env (override=False).
file_values = dotenv_values(ROOT / ".env")
for key in ("APP_BIND_HOST", "APP_PORT"):
    env_value = os.getenv(key)
    file_value = file_values.get(key)
    if env_value and file_value and str(env_value) != str(file_value):
        print(
            f"bind-manager: {key}={env_value} (entorno) difiere de .env={file_value}. "
            "El entorno tiene prioridad; ejecuta 'unset " + key + "' para que mande .env.",
            file=sys.stderr,
        )

try:
    bind_port = int(bind_port_raw)
except ValueError:
    bind_port = 0

if 0 < bind_port < 1024 and os.geteuid() != 0:
    print(
        f"bind-manager: APP_PORT={bind_port} es privilegiado (<1024). "
        "Usa un puerto >=1024 o concede CAP_NET_BIND_SERVICE "
        "(systemd: AmbientCapabilities=CAP_NET_BIND_SERVICE).",
        file=sys.stderr,
    )

bind = f"{bind_host}:{bind_port_raw}"
worker_class = "gthread"
workers = int(os.getenv("GUNICORN_WORKERS", "2"))
threads = int(os.getenv("GUNICORN_THREADS", "4"))
timeout = int(os.getenv("GUNICORN_TIMEOUT", "60"))
max_requests = 1000
max_requests_jitter = 100

accesslog = os.getenv("GUNICORN_ACCESS_LOG", "-")
errorlog = os.getenv("GUNICORN_ERROR_LOG", "-")
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")

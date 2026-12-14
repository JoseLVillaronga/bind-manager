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

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

load_dotenv(ROOT / ".env")

bind = f"{os.getenv('APP_BIND_HOST', '0.0.0.0')}:{os.getenv('APP_PORT', '8080')}"
worker_class = "gthread"
workers = int(os.getenv("GUNICORN_WORKERS", "2"))
threads = int(os.getenv("GUNICORN_THREADS", "4"))
timeout = int(os.getenv("GUNICORN_TIMEOUT", "60"))
max_requests = 1000
max_requests_jitter = 100

accesslog = os.getenv("GUNICORN_ACCESS_LOG", "-")
errorlog = os.getenv("GUNICORN_ERROR_LOG", "-")
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")

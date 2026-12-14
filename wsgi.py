"""Punto de entrada WSGI para Gunicorn.

WHEN Gunicorn arranca con `wsgi:app` THEN obtiene la aplicación Flask ya configurada.
"""

from bind_manager import create_app

app = create_app()

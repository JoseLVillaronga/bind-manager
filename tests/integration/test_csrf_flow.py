"""Flujo completo con CSRF activo: login y alta de binding."""

from __future__ import annotations

import re

from bind_manager import create_app

ADMIN_PASSWORD = "AdminPassDePrueba!"


def _token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "no se encontró el token CSRF en el HTML"
    return match.group(1)


def test_flujo_login_y_alta_con_csrf(config, db):
    app = create_app(config=config, db=db)
    client = app.test_client()

    login_html = client.get("/login").get_data(as_text=True)
    login_response = client.post(
        "/login",
        data={
            "csrf_token": _token(login_html),
            "username": "admin",
            "password": ADMIN_PASSWORD,
        },
    )
    assert login_response.status_code == 302

    ports_html = client.get("/ports").get_data(as_text=True)
    create_response = client.post(
        "/ports",
        data={
            "csrf_token": _token(ports_html),
            "name": "web-interna",
            "local_host": "127.0.0.1",
            "local_port": "8000",
            "public_host": "0.0.0.0",
            "public_port": "18080",
        },
    )
    assert create_response.status_code == 302, create_response.get_data(as_text=True)[:300]
    assert db.port_bindings.find_one({"name": "web-interna"}) is not None

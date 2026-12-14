"""Salud y redirección raíz."""

from __future__ import annotations


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "app": "bind-manager"}


def test_raiz_anonima_redirige_a_login(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_404_renderiza_pagina(client):
    response = client.get("/ruta-inexistente")
    assert response.status_code == 404
    assert "Ruta no encontrada" in response.get_data(as_text=True)


def test_login_usa_assets_locales_sin_internet(client):
    body = client.get("/login").get_data(as_text=True)
    assert "/static/vendor/tailwindcss.js" in body
    assert "/static/vendor/htmx.min.js" in body
    assert "/static/img/favicon.svg" in body
    assert "https://" not in body


def test_favicon_local(client):
    assert client.get("/static/img/favicon.svg").status_code == 200

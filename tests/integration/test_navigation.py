"""Navegación: un solo enlace por sección y sin ítems de fase obsoletos."""

from __future__ import annotations

ADMIN_PASSWORD = "AdminPassDePrueba!"


def test_nav_sin_duplicado_de_listas_de_ip(client):
    client.post("/login", data={"username": "admin", "password": ADMIN_PASSWORD})
    body = client.get("/dashboard").get_data(as_text=True)

    assert body.count('href="/security"') == 2
    assert 'aria-disabled="true"' not in body
    assert 'uppercase tracking-wide">fase 3' not in body
    assert "GUI · fase 3" in body

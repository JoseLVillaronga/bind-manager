"""GUI de listas de IP."""

from __future__ import annotations

from datetime import timedelta

from bind_manager.policy import repository as policy_repository
from bind_manager.shared.clock import utcnow
from bind_manager.users import service as users_service

ADMIN_PASSWORD = "AdminPassDePrueba!"
USER_PASSWORD = "ClaveSegura123!"


def _login_admin(client):
    return client.post(
        "/login",
        data={"username": "admin", "password": ADMIN_PASSWORD},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )


def _create(client, **overrides):
    data = {
        "scope": "global",
        "binding_name": "",
        "kind": "deny",
        "cidr": "203.0.113.0/24",
        "reason": "pruebas",
        "expires_minutes": "0",
    }
    data.update(overrides)
    return client.post("/security", data=data)


def test_listas_requiere_admin(client, db):
    assert client.get("/security").status_code == 302

    users_service.create_user(db, username="operador1", password=USER_PASSWORD)
    client.post(
        "/login",
        data={"username": "operador1", "password": USER_PASSWORD},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert client.get("/security").status_code == 403
    assert _create(client).status_code == 403


def test_lista_vacia(client):
    _login_admin(client)
    body = client.get("/security").get_data(as_text=True)
    assert "No hay reglas de IP" in body
    assert "Sin listas, todo el tráfico está permitido" in body


def test_crear_regla_global(client, db):
    _login_admin(client)
    assert _create(client).status_code == 302

    rule = db.ip_rules.find_one({"cidr": "203.0.113.0/24"})
    assert rule is not None
    assert rule["scope"] == "global"
    assert rule["kind"] == "deny"
    assert rule["source"] == "manual"
    assert rule["expires_at"] is None
    assert db.audit_log.find_one({"action": "ip_rule.create"}) is not None


def test_crear_regla_por_binding(client, db):
    _login_admin(client)
    client.post(
        "/ports",
        data={
            "name": "web-interna",
            "local_host": "127.0.0.1",
            "local_port": "8000",
            "public_host": "0.0.0.0",
            "public_port": "18080",
        },
    )
    response = _create(
        client,
        scope="binding",
        binding_name="web-interna",
        kind="allow",
        cidr="192.168.1.10/32",
        expires_minutes="5",
    )
    assert response.status_code == 302
    rule = db.ip_rules.find_one({"scope": "binding"})
    assert rule["binding_name"] == "web-interna"
    assert rule["kind"] == "allow"
    assert rule["expires_at"] is not None


def test_binding_inexistente(client):
    _login_admin(client)
    response = _create(client, scope="binding", binding_name="fantasma")
    assert response.status_code == 400
    assert "no existe" in response.get_data(as_text=True)


def test_cidr_invalido(client):
    _login_admin(client)
    response = _create(client, cidr="no-es-red")
    assert response.status_code == 400
    assert "CIDR" in response.get_data(as_text=True)


def test_regla_duplicada(client):
    _login_admin(client)
    _create(client)
    response = _create(client)
    assert response.status_code == 400
    assert "Ya existe" in response.get_data(as_text=True)


def test_alta_invalida_de_caducidad(client):
    _login_admin(client)
    response = _create(client, expires_minutes="9999999")
    assert response.status_code == 400
    assert "caducidad" in response.get_data(as_text=True).lower()


def test_eliminar_regla_htmx(client, db):
    _login_admin(client)
    _create(client)
    rule = db.ip_rules.find_one({"cidr": "203.0.113.0/24"})
    response = client.post(f"/security/{rule['_id']}/delete", headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert response.get_data(as_text=True) == ""
    assert db.ip_rules.count_documents({}) == 0


def test_muestra_regla_automatica_y_caducidad(client, db):
    _login_admin(client)
    policy_repository.upsert_auto_rule(
        db,
        ip="198.51.100.7",
        reason="10 fallos en 60s",
        expires_at=utcnow() + timedelta(minutes=15),
    )
    body = client.get("/security").get_data(as_text=True)
    assert "198.51.100.7/32" in body
    assert "automática" in body
    assert "10 fallos en 60s" in body


def test_oculta_regla_expirada_pendiente_de_ttl(client, db):
    _login_admin(client)
    policy_repository.upsert_auto_rule(
        db,
        ip="198.51.100.8",
        reason="ya expirada",
        expires_at=utcnow() - timedelta(seconds=5),
    )
    body = client.get("/security").get_data(as_text=True)
    assert "198.51.100.8/32" not in body

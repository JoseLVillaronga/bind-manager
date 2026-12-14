"""GUI de puertos: CRUD, estado y permisos."""

from __future__ import annotations

from datetime import timedelta

from bind_manager.bindings import repository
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
        "name": "web-interna",
        "local_host": "127.0.0.1",
        "local_port": "8000",
        "public_host": "0.0.0.0",
        "public_port": "18080",
    }
    data.update(overrides)
    return client.post("/ports", data=data)


def test_puertos_requiere_admin(client, db):
    assert client.get("/ports").status_code == 302

    users_service.create_user(db, username="operador1", password=USER_PASSWORD)
    client.post(
        "/login",
        data={"username": "operador1", "password": USER_PASSWORD},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert client.get("/ports").status_code == 403
    assert _create(client).status_code == 403


def test_lista_vacia_y_motor_detenido(client):
    _login_admin(client)
    response = client.get("/ports")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Todavía no hay bindings" in body
    assert "motor detenido" in body


def test_crear_binding(client, db):
    _login_admin(client)
    assert _create(client).status_code == 302

    document = db.port_bindings.find_one({"name": "web-interna"})
    assert document is not None
    assert document["enabled"] is True
    assert document["created_by"] == "admin"
    assert document["public_port"] == 18080
    assert db.audit_log.find_one({"action": "binding.create", "target": "web-interna"}) is not None


def test_nombre_duplicado(client, db):
    _login_admin(client)
    _create(client)
    response = _create(client)
    assert response.status_code == 400
    assert "Ya existe" in response.get_data(as_text=True)
    assert db.port_bindings.count_documents({}) == 1


def test_puerto_publico_duplicado(client, db):
    _login_admin(client)
    _create(client)
    response = _create(client, name="otro-servicio")
    assert response.status_code == 400
    assert "ya está asignado" in response.get_data(as_text=True)
    assert db.port_bindings.count_documents({}) == 1


def test_puerto_reservado_por_la_gui(client):
    _login_admin(client)
    response = _create(client, public_port="8080")
    assert response.status_code == 400
    assert "reservado" in response.get_data(as_text=True)


def test_local_host_no_loopback(client):
    _login_admin(client)
    response = _create(client, local_host="192.168.1.50")
    assert response.status_code == 400
    assert "loopback" in response.get_data(as_text=True)


def test_puerto_fuera_de_rango(client):
    _login_admin(client)
    response = _create(client, public_port="70000")
    assert response.status_code == 400
    assert "rango" in response.get_data(as_text=True)


def test_toggle_htmx(client, db):
    _login_admin(client)
    _create(client)
    response = client.post("/ports/web-interna/toggle", headers={"HX-Request": "true"})
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "web-interna" in body
    assert "deshabilitado" in body
    assert db.port_bindings.find_one({"name": "web-interna"})["enabled"] is False


def test_eliminar_borra_estado(client, db):
    _login_admin(client)
    _create(client)
    document = db.port_bindings.find_one({"name": "web-interna"})
    repository.save_binding_state(
        db,
        {"_id": str(document["_id"]), "name": "web-interna", "listening": True, "error": None},
    )

    response = client.post("/ports/web-interna/delete", headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert response.get_data(as_text=True) == ""
    assert db.port_bindings.find_one({"name": "web-interna"}) is None
    assert db.proxy_bindings_state.find_one({"_id": str(document["_id"])}) is None


def test_muestra_motor_activo(client, db):
    _login_admin(client)
    repository.save_engine_state(
        db,
        {"pid": 4242, "last_seen": utcnow(), "listening": 2, "total": 3},
    )
    body = client.get("/ports").get_data(as_text=True)
    assert "motor activo" in body
    assert "4242" in body


def test_muestra_motor_detenido_por_heartbeat_viejo(client, db):
    _login_admin(client)
    repository.save_engine_state(
        db,
        {"pid": 4242, "last_seen": utcnow() - timedelta(seconds=60), "listening": 0, "total": 0},
    )
    assert "motor detenido" in client.get("/ports").get_data(as_text=True)


def test_muestra_error_de_binding(client, db):
    _login_admin(client)
    _create(client)
    document = db.port_bindings.find_one({"name": "web-interna"})
    repository.save_binding_state(
        db,
        {
            "_id": str(document["_id"]),
            "name": "web-interna",
            "listening": False,
            "error": "EADDRINUSE: puerto ocupado",
        },
    )
    body = client.get("/ports").get_data(as_text=True)
    assert "EADDRINUSE" in body
    assert "error" in body


def test_muestra_motor_detenido_cuando_stopped_true(client, db):
    _login_admin(client)
    repository.save_engine_state(
        db,
        {"pid": 4242, "last_seen": utcnow(), "listening": 0, "total": 0, "stopped": True},
    )
    assert "motor detenido" in client.get("/ports").get_data(as_text=True)


def test_binding_listening_con_error_transitorio_sigue_publicado(client, db):
    _login_admin(client)
    _create(client)
    document = db.port_bindings.find_one({"name": "web-interna"})
    repository.save_engine_state(
        db,
        {"pid": 4242, "last_seen": utcnow(), "listening": 1, "total": 1, "stopped": False},
    )
    repository.save_binding_state(
        db,
        {
            "_id": str(document["_id"]),
            "name": "web-interna",
            "listening": True,
            "error": "backend 127.0.0.1:8000: ConnectionRefusedError",
        },
    )
    body = client.get("/ports").get_data(as_text=True)
    assert "publicado" in body
    assert "ConnectionRefusedError" in body


def test_eliminar_binding_borra_reglas_de_ese_binding(client, db):
    _login_admin(client)
    _create(client, name="web-a", public_port="18081")
    _create(client, name="web-b", public_port="18082")
    client.post(
        "/security",
        data={
            "scope": "binding",
            "binding_name": "web-a",
            "kind": "deny",
            "cidr": "203.0.113.1/32",
            "reason": "solo a",
            "expires_minutes": "0",
        },
    )
    client.post(
        "/security",
        data={
            "scope": "binding",
            "binding_name": "web-b",
            "kind": "deny",
            "cidr": "203.0.113.2/32",
            "reason": "solo b",
            "expires_minutes": "0",
        },
    )
    client.post(
        "/security",
        data={
            "scope": "global",
            "binding_name": "",
            "kind": "deny",
            "cidr": "203.0.113.3/32",
            "reason": "global",
            "expires_minutes": "0",
        },
    )

    assert client.post("/ports/web-a/delete").status_code == 302
    assert db.ip_rules.find_one({"scope": "binding", "binding_name": "web-a"}) is None
    assert db.ip_rules.find_one({"scope": "binding", "binding_name": "web-b"}) is not None
    assert db.ip_rules.find_one({"scope": "global"}) is not None


def test_ports_index_incluye_polling_htmx(client):
    _login_admin(client)
    body = client.get("/ports").get_data(as_text=True)
    assert 'hx-get="/ports/status"' in body
    assert 'hx-trigger="every 3s"' in body


def test_ports_status_fragment_actualiza_badge_y_lista(client, db):
    assert client.get("/ports/status").status_code == 302
    _login_admin(client)
    _create(client)

    repository.save_engine_state(
        db,
        {"pid": 5151, "last_seen": utcnow(), "listening": 1, "total": 1, "stopped": False},
    )
    active = client.get("/ports/status")
    assert active.status_code == 200
    active_body = active.get_data(as_text=True)
    assert 'id="engine-status-badge" hx-swap-oob="true"' in active_body
    assert "motor activo" in active_body
    assert "5151" in active_body
    assert "web-interna" in active_body

    repository.save_engine_state(
        db,
        {"pid": 5151, "last_seen": utcnow(), "listening": 0, "total": 0, "stopped": True},
    )
    stopped_body = client.get("/ports/status").get_data(as_text=True)
    assert "motor detenido" in stopped_body

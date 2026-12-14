"""Autenticación admin: red permitida, bloqueo, sesión y CSRF."""

from __future__ import annotations

from bind_manager import create_app

ADMIN_PASSWORD = "AdminPassDePrueba!"
OUTSIDE_IP = "10.0.0.5"


def _post_login(client, password=ADMIN_PASSWORD, ip=None):
    environ = {"REMOTE_ADDR": ip} if ip else {}
    return client.post("/login", data={"password": password}, environ_base=environ)


def test_login_renderiza_formulario(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert "Acceso de administración" in response.get_data(as_text=True)


def test_password_incorrecta_401_y_auditada(client, db):
    response = _post_login(client, password="incorrecta")
    assert response.status_code == 401
    entry = db.audit_log.find_one({"action": "login", "result": "denied_password"})
    assert entry is not None
    assert entry["src_ip"] == "127.0.0.1"


def test_login_correcto_y_dashboard(client, db):
    response = _post_login(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")

    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert "Dashboard" in dashboard.get_data(as_text=True)
    assert db.audit_log.count_documents({"action": "login", "result": "allowed"}) == 1


def test_login_desde_fuera_de_local_net_denegado(client, db):
    response = _post_login(client, ip=OUTSIDE_IP)
    assert response.status_code == 403
    assert "red local" in response.get_data(as_text=True)
    assert db.audit_log.find_one({"action": "login", "result": "denied_network"}) is not None

    assert client.get("/dashboard").status_code == 302


def test_bloqueo_temporal_tras_max_intentos(client, db):
    for _ in range(5):
        assert _post_login(client, password="mala").status_code == 401
    blocked = _post_login(client)
    assert blocked.status_code == 429
    assert "_id" in db.login_attempts.find_one({"_id": "127.0.0.1"})


def test_login_correcto_limpia_contador(client, db):
    for _ in range(2):
        _post_login(client, password="mala")
    assert _post_login(client).status_code == 302
    assert db.login_attempts.count_documents({}) == 0


def test_guard_revalida_red_en_cada_request(client, db):
    _post_login(client)
    denied = client.get("/dashboard", environ_base={"REMOTE_ADDR": OUTSIDE_IP})
    assert denied.status_code == 403
    assert db.audit_log.find_one({"action": "session.guard", "result": "denied_network"}) is not None

    assert client.get("/dashboard").status_code == 302


def test_next_externo_se_ignora(client):
    response = client.post(
        "/login?next=//evil.example",
        data={"password": ADMIN_PASSWORD},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


def test_next_interno_se_respeta(client):
    response = client.post(
        "/login?next=/users",
        data={"password": ADMIN_PASSWORD},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/users")


def test_logout_limpia_sesion(client):
    _post_login(client)
    response = client.post("/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    assert client.get("/dashboard").status_code == 302


def test_csrf_protege_post_sin_token(config, db):
    protected = create_app(config=config, db=db)
    response = protected.test_client().post("/login", data={"password": ADMIN_PASSWORD})
    assert response.status_code == 400

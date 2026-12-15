"""Autenticación admin: red permitida, bloqueo, sesión y CSRF."""

from __future__ import annotations

from bind_manager import create_app
from bind_manager.users import service as users_service

ADMIN_PASSWORD = "AdminPassDePrueba!"
OUTSIDE_IP = "10.0.0.5"
USER_PASSWORD = "ClaveSegura123!"


def _post_login(client, password=ADMIN_PASSWORD, ip=None, username="admin"):
    environ = {"REMOTE_ADDR": ip} if ip else {}
    return client.post(
        "/login",
        data={"username": username, "password": password},
        environ_base=environ,
    )


def test_login_renderiza_formulario(client):
    response = client.get("/login")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Acceso" in body
    assert "cuenta creada por el administrador" in body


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
    assert db.login_attempts.find_one({"_id": "127.0.0.1|admin"}) is not None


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
        data={"username": "admin", "password": ADMIN_PASSWORD},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


def test_next_interno_se_respeta(client):
    response = client.post(
        "/login?next=/users",
        data={"username": "admin", "password": ADMIN_PASSWORD},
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
    response = protected.test_client().post(
        "/login", data={"username": "admin", "password": ADMIN_PASSWORD}
    )
    assert response.status_code == 400


def _create_user(db, username="operador1"):
    users_service.create_user(db, username=username, password=USER_PASSWORD)


def test_login_usuario_normal(client, db):
    _create_user(db)
    response = _post_login(client, password=USER_PASSWORD, username="operador1")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")

    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    body = dashboard.get_data(as_text=True)
    assert "operador1" in body
    assert "rol user" in body
    assert "Gestionar" not in body


def test_usuario_normal_puede_entrar_desde_fuera_de_local_net(client, db):
    _create_user(db)
    response = _post_login(client, password=USER_PASSWORD, username="operador1", ip=OUTSIDE_IP)
    assert response.status_code == 302


def test_usuario_deshabilitado_no_entra(client, db):
    _create_user(db)
    users_service.toggle_enabled(db, "operador1")
    response = _post_login(client, password=USER_PASSWORD, username="operador1")
    assert response.status_code == 403
    assert "deshabilitada" in response.get_data(as_text=True)
    assert db.audit_log.find_one({"action": "login", "result": "disabled"}) is not None


def test_usuario_password_incorrecta(client, db):
    _create_user(db)
    response = _post_login(client, password="otra-clave-larga", username="operador1")
    assert response.status_code == 401
    assert "Credenciales incorrectas" in response.get_data(as_text=True)


def test_usuario_inexistente(client):
    response = _post_login(client, password=USER_PASSWORD, username="fantasma")
    assert response.status_code == 401


def test_usuario_no_puede_gestionar_cuentas(client, db):
    _create_user(db)
    _post_login(client, password=USER_PASSWORD, username="operador1")

    assert client.get("/users").status_code == 403
    assert client.post("/users", data={"username": "otro", "password": USER_PASSWORD}).status_code == 403
    denied_htmx = client.post("/users/operador1/toggle", headers={"HX-Request": "true"})
    assert denied_htmx.status_code == 403


def test_bloqueo_por_usuario_no_afecta_al_admin(client, db):
    _create_user(db)
    for _ in range(5):
        assert _post_login(client, password="mala", username="operador1").status_code == 401
    assert _post_login(client, password="mala", username="operador1").status_code == 429
    assert _post_login(client).status_code == 302
    assert db.login_attempts.find_one({"_id": "127.0.0.1|operador1"}) is not None


def test_deshabilitar_cuenta_corta_su_sesion_activa(client, db):
    _create_user(db)
    assert _post_login(client, password=USER_PASSWORD, username="operador1").status_code == 302
    assert client.get("/dashboard").status_code == 200

    users_service.toggle_enabled(db, "operador1")

    denied = client.get("/dashboard")
    assert denied.status_code == 403
    assert "ya no está activa" in denied.get_data(as_text=True)
    assert db.audit_log.find_one({"action": "session.guard", "result": "disabled_or_missing"}) is not None
    assert client.get("/dashboard").status_code == 302


def test_fallo_tras_lockout_expirado_reinicia_contador(client, db):
    from datetime import timedelta

    from bind_manager.shared.clock import utcnow

    for _ in range(5):
        assert _post_login(client, password="mala").status_code == 401
    assert _post_login(client, password="mala").status_code == 429

    db.login_attempts.update_one(
        {"_id": "127.0.0.1|admin"},
        {"$set": {"locked_until": utcnow() - timedelta(seconds=1)}},
    )
    assert _post_login(client, password="mala").status_code == 401
    doc = db.login_attempts.find_one({"_id": "127.0.0.1|admin"})
    assert doc["failures"] == 1
    assert "locked_until" not in doc
    assert _post_login(client, password="mala").status_code == 401


def test_dashboard_usuario_normal_no_expone_datos_internos(client, db):
    from bind_manager.bindings import repository as bindings_repository
    from bind_manager.shared.clock import utcnow

    bindings_repository.save_engine_state(
        db,
        {"pid": 4242, "last_seen": utcnow(), "listening": 1, "total": 1, "stopped": False},
    )
    _create_user(db)
    _post_login(client, password=USER_PASSWORD, username="operador1")

    dashboard = client.get("/dashboard").get_data(as_text=True)
    assert 'hx-get="/dashboard/status"' in dashboard
    assert "127.0.0.0/8" not in dashboard
    assert "bind_manager_test" not in dashboard
    assert "pid 4242" not in dashboard

    fragment = client.get("/dashboard/status")
    assert fragment.status_code == 200
    frag_body = fragment.get_data(as_text=True)
    assert "1 listeners activos" in frag_body
    assert "pid 4242" not in frag_body


def test_usuario_mongo_con_rol_admin_opera_desde_fuera_de_local_net(client, db):
    users_service.create_user(db, username="gestor1", password=USER_PASSWORD, role="admin")
    response = _post_login(client, password=USER_PASSWORD, username="gestor1", ip=OUTSIDE_IP)
    assert response.status_code == 302

    assert client.get("/dashboard", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 200
    assert client.get("/users", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 200
    assert client.get("/ports", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 200
    assert client.get("/security", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 200


def test_deshabilitar_usuario_mongo_admin_corta_su_sesion(client, db):
    users_service.create_user(db, username="gestor1", password=USER_PASSWORD, role="admin")
    assert _post_login(client, password=USER_PASSWORD, username="gestor1", ip=OUTSIDE_IP).status_code == 302
    assert client.get("/users", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 200

    users_service.toggle_enabled(db, "gestor1")
    denied = client.get("/users", environ_base={"REMOTE_ADDR": OUTSIDE_IP})
    assert denied.status_code == 403
    assert "ya no está activa" in denied.get_data(as_text=True)


def test_degradar_usuario_mongo_admin_a_user_revoca_acceso_en_vivo(client, db):
    users_service.create_user(db, username="gestor1", password=USER_PASSWORD, role="admin")
    assert _post_login(client, password=USER_PASSWORD, username="gestor1", ip=OUTSIDE_IP).status_code == 302
    assert client.get("/users", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 200

    users_service.update_user(db, "gestor1", role="user")
    assert client.get("/users", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 403
    assert client.get("/ports", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 403
    assert client.get("/dashboard", environ_base={"REMOTE_ADDR": OUTSIDE_IP}).status_code == 200

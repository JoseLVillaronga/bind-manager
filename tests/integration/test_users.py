"""CRUD de usuarios: validación, reserva de admin y acciones HTMX."""

from __future__ import annotations

from werkzeug.security import check_password_hash

ADMIN_PASSWORD = "AdminPassDePrueba!"
STRONG_PASSWORD = "ClaveSegura123!"


def _login(client):
    return client.post(
        "/login",
        data={"username": "admin", "password": ADMIN_PASSWORD},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )


def _create(client, username="operador1", password=STRONG_PASSWORD):
    return client.post("/users", data={"username": username, "password": password})


def test_usuarios_requiere_sesion(client):
    response = client.get("/users")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_lista_vacia(client):
    _login(client)
    response = client.get("/users")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Usuarios" in body
    assert "Todavía no hay usuarios" in body


def test_crear_usuario_guarda_hash(client, db):
    _login(client)
    assert _create(client).status_code == 302

    user = db.users.find_one({"username": "operador1"})
    assert user is not None
    assert user["role"] == "user"
    assert user["enabled"] is True
    assert user["password_hash"] != STRONG_PASSWORD
    assert check_password_hash(user["password_hash"], STRONG_PASSWORD) is True


def test_crear_normaliza_a_minusculas(client, db):
    _login(client)
    assert _create(client, username="OperadorUno").status_code == 302
    assert db.users.find_one({"username": "operadoruno"}) is not None


def test_admin_reservado_en_mayusculas_y_minusculas(client, db):
    _login(client)
    for username in ("admin", "Admin", "ADMIN"):
        response = _create(client, username=username)
        assert response.status_code == 400
        assert "reservado" in response.get_data(as_text=True)
    assert db.users.count_documents({}) == 0


def test_usuario_duplicado(client, db):
    _login(client)
    _create(client)
    response = _create(client)
    assert response.status_code == 400
    assert "ya existe" in response.get_data(as_text=True)
    assert db.users.count_documents({}) == 1


def test_usuario_invalido(client, db):
    _login(client)
    for username in ("ab", "con espacio", "-empieza-mal"):
        response = _create(client, username=username)
        assert response.status_code == 400
        assert "inválido" in response.get_data(as_text=True)
    assert db.users.count_documents({}) == 0


def test_password_corta(client, db):
    _login(client)
    response = _create(client, password="corta123456")
    assert response.status_code == 400
    assert "corta" in response.get_data(as_text=True)
    assert db.users.count_documents({}) == 0


def test_toggle_deshabilita_y_habilita(client, db):
    _login(client)
    _create(client)
    assert client.post("/users/operador1/toggle").status_code == 302
    assert db.users.find_one({"username": "operador1"})["enabled"] is False

    assert client.post("/users/operador1/toggle").status_code == 302
    assert db.users.find_one({"username": "operador1"})["enabled"] is True


def test_toggle_htmx_devuelve_tarjeta(client, db):
    _login(client)
    _create(client)
    response = client.post("/users/operador1/toggle", headers={"HX-Request": "true"})
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "operador1" in body
    assert "deshabilitado" in body


def test_toggle_usuario_inexistente(client):
    _login(client)
    assert client.post("/users/fantasma/toggle").status_code == 404


def test_eliminar_usuario(client, db):
    _login(client)
    _create(client)
    assert client.post("/users/operador1/delete").status_code == 302
    assert db.users.count_documents({}) == 0


def test_eliminar_htmx_devuelve_vacio(client, db):
    _login(client)
    _create(client)
    response = client.post("/users/operador1/delete", headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert response.get_data(as_text=True) == ""


def test_eliminar_admin_rechazado(client):
    _login(client)
    assert client.post("/users/admin/delete").status_code == 400


def test_eliminar_inexistente(client):
    _login(client)
    assert client.post("/users/fantasma/delete").status_code == 400


def test_crear_anonimo_redirige_a_login(client, db):
    response = _create(client)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]
    assert db.users.count_documents({}) == 0


def test_operaciones_usuario_registran_auditoria(client, db):
    _login(client)
    assert _create(client, username="operador1").status_code == 302
    assert client.post("/users/operador1/toggle").status_code == 302
    assert client.post("/users/operador1/delete").status_code == 302

    assert db.audit_log.find_one({"action": "user.create", "target": "operador1"}) is not None
    toggle_log = db.audit_log.find_one({"action": "user.toggle", "target": "operador1"})
    assert toggle_log is not None
    assert toggle_log["detail"] == {"enabled": False}
    assert db.audit_log.find_one({"action": "user.delete", "target": "operador1"}) is not None

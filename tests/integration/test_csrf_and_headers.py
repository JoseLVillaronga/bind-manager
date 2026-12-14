"""Manejo de CSRF y cabeceras HTTP."""

from __future__ import annotations

from bind_manager import create_app


def test_csrf_en_login_muestra_mensaje_util(config, db):
    app = create_app(config=config, db=db)
    response = app.test_client().post(
        "/login", data={"username": "admin", "password": "x" * 10}
    )
    assert response.status_code == 400
    body = response.get_data(as_text=True)
    assert "bloqueó las cookies" in body
    assert "Bad Request" not in body


def test_csrf_en_ruta_protegida_redirige_a_login(config, db):
    app = create_app(config=config, db=db)
    response = app.test_client().post("/ports", data={})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_csrf_con_sesion_redirige_al_dashboard(config, db):
    app = create_app(config=config, db=db)
    client = app.test_client()
    with client.session_transaction() as flask_session:
        flask_session["identity"] = {"username": "admin", "role": "admin", "login_at": "2026-01-01T00:00:00"}

    response = client.post("/ports", data={})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


def test_csrf_htmx_usa_hx_redirect(config, db):
    app = create_app(config=config, db=db)
    response = app.test_client().post("/ports", data={}, headers={"HX-Request": "true"})
    assert response.status_code == 400
    assert response.headers["HX-Redirect"].endswith("/login")


def test_csrf_htmx_con_sesion_redirige_al_dashboard(config, db):
    app = create_app(config=config, db=db)
    client = app.test_client()
    with client.session_transaction() as flask_session:
        flask_session["identity"] = {"username": "admin", "role": "admin", "login_at": "2026-01-01T00:00:00"}

    response = client.post("/ports", data={}, headers={"HX-Request": "true"})
    assert response.status_code == 400
    assert response.headers["HX-Redirect"].endswith("/dashboard")


def test_cabeceras_de_seguridad_y_no_store(client):
    response = client.get("/login")
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "same-origin"
    assert response.headers["Cache-Control"] == "no-store"


def test_estaticos_conservan_su_cache(client):
    response = client.get("/static/css/app.css")
    assert response.status_code == 200
    assert response.headers.get("Cache-Control") != "no-store"


def test_cookie_de_sesion_es_httponly_y_lax(client):
    response = client.get("/login")
    cookie = response.headers.get("Set-Cookie", "")
    assert cookie.startswith("bind_manager_8080_session=")
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    assert "Secure" not in cookie


def test_cookie_no_usa_nombre_generico(config, db):
    app = create_app(config=config, db=db)
    assert app.config["SESSION_COOKIE_NAME"] != "session"


def test_cookie_session_ajena_no_pisa_la_gui(client):
    client.post("/login", data={"username": "admin", "password": "AdminPassDePrueba!"})
    client.set_cookie("session", "cookie-de-otro-servicio")
    assert client.get("/dashboard").status_code == 200
    assert client.get("/ports").status_code == 200

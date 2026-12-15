"""Fábrica de la aplicación Flask (solo GUI).

El proxy-engine NO vive aquí: es un proceso independiente que comparte únicamente
MongoDB con esta aplicación.
"""

from __future__ import annotations

from datetime import timedelta

from flask import Flask, Response, jsonify, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from bind_manager.audit import service as audit
from bind_manager.auth.identity import ADMIN_USERNAME
from bind_manager.config import Config, get_config
from bind_manager.net import cidr, client_ip
from bind_manager.shared import errors
from bind_manager.shared import headers as security_headers
from bind_manager.storage import ensure_indexes
from bind_manager.users import repository as users_repository

SESSION_HOURS = 8
MAX_CONTENT_LENGTH = 256 * 1024
PUBLIC_ENDPOINTS = frozenset({"auth.login", "static", "healthz", "root"})


def create_app(config: Config | None = None, db=None) -> Flask:
    """Construye la aplicación. `db` permite inyectar MongoDB en tests."""
    app = Flask(__name__)
    cfg = config or get_config()

    app.config.update(
        SECRET_KEY=cfg.app_secret_key,
        SESSION_COOKIE_NAME=cfg.session_cookie_name,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=cfg.cookie_secure,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=SESSION_HOURS),
        MAX_CONTENT_LENGTH=MAX_CONTENT_LENGTH,
    )

    app.extensions["bind_manager_config"] = cfg
    if cfg.cookie_secure:
        app.logger.warning(
            "config.cookie_secure=true: la cookie de sesión solo viaja por HTTPS. "
            "Si la GUI se sirve por HTTP, el login fallará con CSRF."
        )
    if db is None:
        client = MongoClient(cfg.mongo_uri, serverSelectionTimeoutMS=3000, appname="bind-manager-web")
        db = client[cfg.mongo_db]
    app.extensions["db"] = db

    CSRFProtect(app)
    try:
        ensure_indexes(db)
    except PyMongoError:
        app.logger.warning("storage.indexes omitidos: MongoDB no disponible al arrancar")

    from bind_manager.auth.routes import bp as auth_bp
    from bind_manager.bindings.routes import bp as ports_bp
    from bind_manager.dashboard.routes import bp as dashboard_bp
    from bind_manager.policy.routes import bp as security_bp
    from bind_manager.users.routes import bp as users_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(ports_bp)
    app.register_blueprint(security_bp)
    app.register_blueprint(dashboard_bp)

    app.add_url_rule("/healthz", "healthz", _healthz, methods=["GET"])
    app.add_url_rule("/", "root", _root, methods=["GET"])

    _register_network_guard(app, cfg)
    security_headers.register(app)
    errors.register(app)
    return app


def _healthz():
    return jsonify(status="ok", app="bind-manager")


def _root():
    if session.get("identity"):
        return redirect(url_for("dashboard.index"))
    return redirect(url_for("auth.login"))


def _register_network_guard(app: Flask, cfg: Config) -> None:
    """Revalida la sesión en cada request.

    Usuario reservado `admin`: la IP de origen debe seguir en LOCAL_NET.
    Cuentas de MongoDB (rol `user` o `admin`): la cuenta debe existir, seguir
    habilitada y su rol en sesión se sincroniza con MongoDB.
    """

    def _deny_session(reason: str):
        if request.headers.get("HX-Request") == "true":
            response = Response(status=403)
            response.headers["HX-Redirect"] = url_for("auth.login")
            return response
        return render_template("errors/403.html", reason=reason), 403

    @app.before_request
    def _enforce_session_validity():
        if request.endpoint in PUBLIC_ENDPOINTS:
            return None
        identity = session.get("identity")
        if not identity:
            return None

        db = app.extensions["db"]
        ip = client_ip.resolve_client_ip(
            request.remote_addr,
            request.headers.get("X-Forwarded-For"),
            cfg.trusted_proxies,
        )

        if identity.get("username") == ADMIN_USERNAME:
            if ip is not None and cidr.ip_in_networks(ip, cfg.local_nets):
                return None
            session.clear()
            audit.record(
                db,
                actor=ADMIN_USERNAME,
                action="session.guard",
                target=request.path,
                result="denied_network",
                src_ip=ip,
            )
            app.logger.warning(
                "auth.session rechazada usuario=admin src_ip=%s ruta=%s motivo=fuera_de_local_net",
                ip,
                request.path,
            )
            return _deny_session("El usuario admin solo puede operar desde la red local configurada.")

        user = users_repository.get_user(db, identity.get("username", ""))
        if user is not None and user.get("enabled", True):
            current_role = user.get("role", "user")
            if identity.get("role") != current_role:
                session["identity"] = {**identity, "role": current_role}
            return None
        session.clear()
        audit.record(
            db,
            actor=identity.get("username", "anonimo"),
            action="session.guard",
            target=request.path,
            result="disabled_or_missing",
            src_ip=ip,
        )
        app.logger.warning(
            "auth.session rechazada usuario=%s ruta=%s motivo=cuenta_inactiva",
            identity.get("username"),
            request.path,
        )
        return _deny_session("La cuenta ya no está activa. Vuelve a iniciar sesión.")

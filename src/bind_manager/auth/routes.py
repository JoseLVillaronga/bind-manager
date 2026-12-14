"""Login y logout de admin y de usuarios normales."""

from __future__ import annotations

import logging

from flask import Blueprint, current_app, redirect, render_template, request, session, url_for

from bind_manager.audit import service as audit
from bind_manager.auth import attempts
from bind_manager.auth.decorators import safe_next
from bind_manager.auth.identity import ADMIN_ROLE, ADMIN_USERNAME, verify_admin_password
from bind_manager.net import cidr, client_ip
from bind_manager.shared.clock import utcnow
from bind_manager.users import service as users_service
from bind_manager.users.service import normalize_username

bp = Blueprint("auth", __name__)
logger = logging.getLogger("bind_manager.auth")

USER_ROLE = "user"
GENERIC_CREDENTIALS_ERROR = "Credenciales incorrectas."


def _config():
    return current_app.extensions["bind_manager_config"]


def _db():
    return current_app.extensions["db"]


def _client_ip() -> str | None:
    cfg = _config()
    return client_ip.resolve_client_ip(
        request.remote_addr, request.headers.get("X-Forwarded-For"), cfg.trusted_proxies
    )


def _render_login(error: str | None, username: str = "", status: int = 200):
    return render_template("auth/login.html", error=error, username=username), status


@bp.route("/login", methods=["GET", "POST"])
def login():
    cfg = _config()
    db = _db()

    if session.get("identity"):
        return redirect(url_for("dashboard.index"))
    if request.method == "GET":
        return _render_login(None)

    ip = _client_ip()
    if ip is None:
        logger.warning("auth.login rechazado motivo=ip_ilegible")
        return _render_login("No se pudo determinar la IP de origen.", status=403)

    username = normalize_username(request.form.get("username"))
    password = request.form.get("password") or ""

    # LOCAL_NET restringe solo al usuario admin. Las cuentas normales no.
    if username == ADMIN_USERNAME and not cidr.ip_in_networks(ip, cfg.local_nets):
        audit.record(db, actor=ADMIN_USERNAME, action="login", target="/login", result="denied_network", src_ip=ip)
        logger.warning("auth.login rechazado usuario=admin src_ip=%s motivo=fuera_de_local_net", ip)
        return _render_login(
            "El usuario admin solo puede acceder desde la red local configurada.",
            username,
            403,
        )

    key = attempts.attempt_key(ip, username)
    if attempts.is_locked(db, key):
        audit.record(db, actor=username or "anonimo", action="login", target="/login", result="locked", src_ip=ip)
        logger.warning("auth.login rechazado usuario=%s src_ip=%s motivo=bloqueo_temporal", username or "anonimo", ip)
        return _render_login(
            "Demasiados intentos fallidos. Reintenta en unos minutos.",
            username,
            429,
        )

    role = None
    if username == ADMIN_USERNAME:
        if verify_admin_password(password, cfg.admin_password):
            role = ADMIN_ROLE
    else:
        user = users_service.authenticate(db, username, password) if username else None
        if user is not None:
            if not user.get("enabled", True):
                audit.record(db, actor=username, action="login", target="/login", result="disabled", src_ip=ip)
                logger.warning("auth.login rechazado usuario=%s src_ip=%s motivo=cuenta_deshabilitada", username, ip)
                return _render_login(
                    "La cuenta está deshabilitada. Contacta con el administrador.",
                    username,
                    403,
                )
            role = user.get("role", USER_ROLE)

    if role is None:
        failures = attempts.register_failure(db, key, cfg.login_max_attempts, cfg.login_lockout_seconds)
        audit.record(
            db,
            actor=username or "anonimo",
            action="login",
            target="/login",
            result="denied_password",
            src_ip=ip,
            detail={"failures": failures},
        )
        logger.warning("auth.login fallido usuario=%s src_ip=%s intento=%s", username or "anonimo", ip, failures)
        return _render_login(GENERIC_CREDENTIALS_ERROR, username, 401)

    attempts.reset(db, key)
    session.clear()
    session.permanent = True
    session["identity"] = {
        "username": username,
        "role": role,
        "login_at": utcnow().isoformat(timespec="seconds"),
    }
    audit.record(db, actor=username, action="login", target="/login", result="allowed", src_ip=ip)
    logger.info("auth.login correcto usuario=%s rol=%s src_ip=%s", username, role, ip)
    return redirect(safe_next(request.args.get("next")) or url_for("dashboard.index"))


@bp.post("/logout")
def logout():
    identity = session.get("identity") or {}
    audit.record(
        _db(),
        actor=identity.get("username", "anonimo"),
        action="logout",
        target="/logout",
        result="allowed",
        src_ip=_client_ip(),
    )
    session.clear()
    return redirect(url_for("auth.login"))

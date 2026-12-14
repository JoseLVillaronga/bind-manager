"""Login y logout del usuario admin."""

from __future__ import annotations

import logging

from flask import Blueprint, current_app, redirect, render_template, request, session, url_for

from bind_manager.audit import service as audit
from bind_manager.auth import attempts
from bind_manager.auth.decorators import safe_next
from bind_manager.auth.identity import ADMIN_ROLE, ADMIN_USERNAME, verify_admin_password
from bind_manager.net import cidr, client_ip
from bind_manager.shared.clock import utcnow

bp = Blueprint("auth", __name__)
logger = logging.getLogger("bind_manager.auth")


def _config():
    return current_app.extensions["bind_manager_config"]


def _db():
    return current_app.extensions["db"]


def _client_ip() -> str | None:
    cfg = _config()
    return client_ip.resolve_client_ip(
        request.remote_addr, request.headers.get("X-Forwarded-For"), cfg.trusted_proxies
    )


@bp.route("/login", methods=["GET", "POST"])
def login():
    cfg = _config()
    db = _db()

    if session.get("identity"):
        return redirect(url_for("dashboard.index"))
    if request.method == "GET":
        return render_template("auth/login.html", error=None)

    ip = _client_ip()
    if ip is None:
        logger.warning("auth.login rechazado motivo=ip_ilegible")
        return render_template("auth/login.html", error="No se pudo determinar la IP de origen."), 403

    if not cidr.ip_in_networks(ip, cfg.local_nets):
        audit.record(db, actor=ADMIN_USERNAME, action="login", target="/login", result="denied_network", src_ip=ip)
        logger.warning("auth.login rechazado src_ip=%s motivo=fuera_de_local_net", ip)
        return (
            render_template(
                "auth/login.html",
                error="El usuario admin solo puede acceder desde la red local configurada.",
            ),
            403,
        )

    if attempts.is_locked(db, ip):
        audit.record(db, actor=ADMIN_USERNAME, action="login", target="/login", result="locked", src_ip=ip)
        logger.warning("auth.login rechazado src_ip=%s motivo=bloqueo_temporal", ip)
        return (
            render_template(
                "auth/login.html",
                error="Demasiados intentos fallidos. Reintenta en unos minutos.",
            ),
            429,
        )

    password = request.form.get("password") or ""
    if not verify_admin_password(password, cfg.admin_password):
        failures = attempts.register_failure(db, ip, cfg.login_max_attempts, cfg.login_lockout_seconds)
        audit.record(
            db,
            actor=ADMIN_USERNAME,
            action="login",
            target="/login",
            result="denied_password",
            src_ip=ip,
            detail={"failures": failures},
        )
        logger.warning("auth.login fallido src_ip=%s motivo=password intento=%s", ip, failures)
        return render_template("auth/login.html", error="Credenciales incorrectas."), 401

    attempts.reset(db, ip)
    session.clear()
    session.permanent = True
    session["identity"] = {
        "username": ADMIN_USERNAME,
        "role": ADMIN_ROLE,
        "login_at": utcnow().isoformat(timespec="seconds"),
    }
    audit.record(db, actor=ADMIN_USERNAME, action="login", target="/login", result="allowed", src_ip=ip)
    logger.info("auth.login correcto src_ip=%s", ip)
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

"""Rutas de gestión de usuarios. Solo admin autenticado."""

from __future__ import annotations

from flask import Blueprint, current_app, redirect, render_template, request, session, url_for

from bind_manager.audit import service as audit
from bind_manager.auth.decorators import admin_required
from bind_manager.net import client_ip
from bind_manager.users import repository, service

bp = Blueprint("users", __name__, url_prefix="/users")


def _db():
    return current_app.extensions["db"]


def _cfg():
    return current_app.extensions["bind_manager_config"]


def _actor() -> str:
    return (session.get("identity") or {}).get("username", "anonimo")


def _src_ip(cfg) -> str | None:
    return client_ip.resolve_client_ip(
        request.remote_addr, request.headers.get("X-Forwarded-For"), cfg.trusted_proxies
    )


def _is_htmx() -> bool:
    return request.headers.get("HX-Request") == "true"


@bp.get("")
@admin_required
def index():
    return render_template(
        "users/index.html",
        users=repository.list_users(_db()),
        error=None,
        form={"username": ""},
    )


@bp.post("")
@admin_required
def create():
    db = _db()
    cfg = _cfg()
    username = request.form.get("username") or ""
    password = request.form.get("password") or ""
    try:
        user = service.create_user(db, username=username, password=password)
    except service.UserError as exc:
        return (
            render_template(
                "users/index.html",
                users=repository.list_users(db),
                error=str(exc),
                form={"username": username},
            ),
            400,
        )
    audit.record(
        db,
        actor=_actor(),
        action="user.create",
        target=user["username"],
        result="allowed",
        src_ip=_src_ip(cfg),
    )
    return redirect(url_for("users.index"))


@bp.post("/<username>/toggle")
@admin_required
def toggle(username: str):
    db = _db()
    cfg = _cfg()
    try:
        user = service.toggle_enabled(db, username)
    except service.UserError as exc:
        return str(exc), 404
    audit.record(
        db,
        actor=_actor(),
        action="user.toggle",
        target=user["username"],
        result="allowed",
        src_ip=_src_ip(cfg),
        detail={"enabled": user.get("enabled", True)},
    )
    if _is_htmx():
        return render_template("users/_card.html", user=user)
    return redirect(url_for("users.index"))


@bp.post("/<username>/delete")
@admin_required
def delete(username: str):
    db = _db()
    cfg = _cfg()
    try:
        service.delete_user(db, username)
    except service.UserError as exc:
        return str(exc), 400
    audit.record(
        db,
        actor=_actor(),
        action="user.delete",
        target=service.normalize_username(username),
        result="allowed",
        src_ip=_src_ip(cfg),
    )
    if _is_htmx():
        return ""
    return redirect(url_for("users.index"))

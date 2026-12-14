"""Rutas de gestión de usuarios. Solo admin autenticado."""

from __future__ import annotations

from flask import Blueprint, current_app, redirect, render_template, request, url_for

from bind_manager.auth.decorators import login_required
from bind_manager.users import repository, service

bp = Blueprint("users", __name__, url_prefix="/users")


def _db():
    return current_app.extensions["db"]


def _is_htmx() -> bool:
    return request.headers.get("HX-Request") == "true"


@bp.get("")
@login_required
def index():
    return render_template(
        "users/index.html",
        users=repository.list_users(_db()),
        error=None,
        form={"username": ""},
    )


@bp.post("")
@login_required
def create():
    username = request.form.get("username") or ""
    password = request.form.get("password") or ""
    try:
        service.create_user(_db(), username=username, password=password)
    except service.UserError as exc:
        return (
            render_template(
                "users/index.html",
                users=repository.list_users(_db()),
                error=str(exc),
                form={"username": username},
            ),
            400,
        )
    return redirect(url_for("users.index"))


@bp.post("/<username>/toggle")
@login_required
def toggle(username: str):
    try:
        user = service.toggle_enabled(_db(), username)
    except service.UserError as exc:
        return str(exc), 404
    if _is_htmx():
        return render_template("users/_card.html", user=user)
    return redirect(url_for("users.index"))


@bp.post("/<username>/delete")
@login_required
def delete(username: str):
    try:
        service.delete_user(_db(), username)
    except service.UserError as exc:
        return str(exc), 400
    if _is_htmx():
        return ""
    return redirect(url_for("users.index"))

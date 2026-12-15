"""Decoradores de autenticación y autorización."""

from __future__ import annotations

from functools import wraps

from flask import Response, redirect, render_template, request, session, url_for

ADMIN_ROLE = "admin"


def safe_next(target: str | None) -> str | None:
    """Solo acepta rutas internas. Bloquea //host y esquemas externos."""
    if not target:
        return None
    if not target.startswith("/") or target.startswith("//"):
        return None
    return target


def _deny_anonymous():
    if request.headers.get("HX-Request") == "true":
        response = Response(status=401)
        response.headers["HX-Redirect"] = url_for("auth.login")
        return response
    return redirect(url_for("auth.login", next=request.path))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("identity"):
            return _deny_anonymous()
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    """Exige sesión con rol admin. El rol 'user' solo accede al dashboard."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        identity = session.get("identity")
        if not identity:
            return _deny_anonymous()
        if identity.get("role") != ADMIN_ROLE:
            if request.headers.get("HX-Request") == "true":
                response = Response(status=403)
                response.headers["HX-Redirect"] = url_for("dashboard.index")
                return response
            return (
                render_template(
                    "errors/403.html",
                    reason="Solo usuarios con rol administrador pueden acceder a esta sección.",
                ),
                403,
            )
        return view(*args, **kwargs)

    return wrapped

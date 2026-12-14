"""Decoradores de autenticación."""

from __future__ import annotations

from functools import wraps

from flask import Response, redirect, request, session, url_for


def safe_next(target: str | None) -> str | None:
    """Solo acepta rutas internas. Bloquea //host y esquemas externos."""
    if not target:
        return None
    if not target.startswith("/") or target.startswith("//"):
        return None
    return target


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("identity"):
            if request.headers.get("HX-Request") == "true":
                response = Response(status=401)
                response.headers["HX-Redirect"] = url_for("auth.login")
                return response
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped

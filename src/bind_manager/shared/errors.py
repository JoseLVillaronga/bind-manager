"""Manejadores de error con diagnóstico explícito."""

from __future__ import annotations

from flask import render_template, request
from flask_wtf.csrf import CSRFError
from pymongo.errors import PyMongoError


def register(app) -> None:
    @app.errorhandler(403)
    def forbidden(error):
        return render_template("errors/403.html", reason=getattr(error, "description", None)), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(CSRFError)
    def csrf_rejected(error):
        app.logger.warning(
            "csrf.rechazado ruta=%s motivo=%s cookie_presente=%s",
            request.path,
            error.description,
            bool(request.cookies.get(app.config["SESSION_COOKIE_NAME"])),
        )
        if request.endpoint == "auth.login":
            return (
                render_template(
                    "auth/login.html",
                    error=(
                        "La sesión expiró o el navegador bloqueó las cookies. "
                        "Recarga la página y vuelve a intentarlo."
                    ),
                    username=request.form.get("username", ""),
                ),
                400,
            )
        return (
            render_template(
                "errors/400.html",
                reason=(
                    "Token CSRF inválido o sesión caducada. "
                    "Recarga la página con Ctrl+Shift+R y vuelve a intentarlo."
                ),
            ),
            400,
        )

    @app.errorhandler(PyMongoError)
    def storage_unavailable(error):
        app.logger.error("storage.mongo no disponible: %s", type(error).__name__)
        return (
            render_template(
                "errors/503.html",
                reason="MongoDB no responde. Revisa MONGO_HOST, credenciales y el servicio mongod.",
            ),
            503,
        )

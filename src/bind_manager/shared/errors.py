"""Manejadores de error con diagnóstico explícito."""

from __future__ import annotations

from flask import render_template
from pymongo.errors import PyMongoError


def register(app) -> None:
    @app.errorhandler(403)
    def forbidden(error):
        return render_template("errors/403.html", reason=getattr(error, "description", None)), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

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

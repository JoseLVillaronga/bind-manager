"""Manejadores de error con diagnóstico explícito."""

from __future__ import annotations

from flask import Response, flash, redirect, render_template, request, session, url_for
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
        cookie_name = app.config["SESSION_COOKIE_NAME"]
        app.logger.warning(
            "csrf.rechazado ruta=%s metodo=%s motivo=%s cookies_sesion=%s "
            "sesion_csrf=%s sesion_identidad=%s src_ip=%s referer=%s",
            request.path,
            request.method,
            error.description,
            len(request.cookies.getlist(cookie_name)),
            bool(session.get("csrf_token")),
            bool(session.get("identity")),
            request.remote_addr,
            request.headers.get("Referer", "-"),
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
        if request.headers.get("HX-Request") == "true":
            response = Response(status=400)
            response.headers["HX-Redirect"] = (
                url_for("dashboard.index") if session.get("identity") else url_for("auth.login")
            )
            return response
        if session.get("identity"):
            flash("El token de seguridad caducó o la sesión cambió. Reintenta la operación.", "error")
            return redirect(url_for("dashboard.index"))
        flash("La sesión expiró. Vuelve a iniciar sesión.", "error")
        return redirect(url_for("auth.login"))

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

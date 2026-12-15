"""Rutas de listas de IP. Solo rol admin."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

from bind_manager.audit import service as audit
from bind_manager.auth.decorators import admin_required
from bind_manager.bindings import repository as bindings_repository
from bind_manager.net import client_ip
from bind_manager.policy import repository, service, settings
from bind_manager.shared.clock import utcnow

bp = Blueprint("security", __name__, url_prefix="/security")

FORM_FIELDS = ("scope", "binding_name", "kind", "cidr", "reason", "expires_minutes")
DEFAULT_FORM = {
    "scope": "global",
    "binding_name": "",
    "kind": "deny",
    "cidr": "",
    "reason": "",
    "expires_minutes": "0",
}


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


def _render_index(
    error: str | None = None,
    form: dict | None = None,
    settings_error: str | None = None,
    settings_form: dict | None = None,
    status_code: int = 200,
):
    db = _db()
    cfg = _cfg()
    now = utcnow()
    rules = []
    for document in repository.list_rules(db):
        expires_at = document.get("expires_at")
        if expires_at is not None and expires_at <= now:
            continue
        rules.append({**document, "_id": str(document["_id"])})
    env_auto_block = settings.from_config(cfg)
    auto_block = settings.resolve_auto_block_settings(db, env_auto_block)
    effective_settings_form = settings_form or {
        "enabled": auto_block.enabled,
        "threshold": str(auto_block.threshold),
        "window_seconds": str(auto_block.window_seconds),
        "block_seconds": str(auto_block.block_seconds),
        "max_connections_per_ip": str(auto_block.max_connections_per_ip),
        "rate_limit_count": str(auto_block.rate_limit_count),
        "rate_limit_window_seconds": str(auto_block.rate_limit_window_seconds),
        "retry_seconds": str(auto_block.retry_seconds),
    }
    return (
        render_template(
            "security/index.html",
            rules=rules,
            bindings=bindings_repository.list_bindings(db),
            error=error,
            form=form or DEFAULT_FORM,
            auto_block=auto_block,
            env_auto_block=env_auto_block,
            settings_form=effective_settings_form,
            settings_error=settings_error,
            poll_seconds=cfg.proxy_poll_seconds,
        ),
        status_code,
    )


@bp.get("")
@admin_required
def index():
    return _render_index()


@bp.post("")
@admin_required
def create():
    db = _db()
    cfg = _cfg()
    form = {field: request.form.get(field, "") for field in FORM_FIELDS}
    binding_names = {binding["name"] for binding in bindings_repository.list_bindings(db)}
    try:
        rule = service.create_rule(
            db,
            scope=form["scope"],
            binding_name=form["binding_name"],
            kind=form["kind"],
            cidr=form["cidr"],
            reason=form["reason"],
            expires_minutes=form["expires_minutes"],
            created_by=_actor(),
            binding_names=binding_names,
        )
    except service.RuleError as exc:
        return _render_index(error=str(exc), form=form, status_code=400)

    audit.record(
        db,
        actor=_actor(),
        action="ip_rule.create",
        target=str(rule.get("cidr", "")),
        result="allowed",
        src_ip=_src_ip(cfg),
        detail={"scope": rule.get("scope"), "kind": rule.get("kind")},
    )
    return redirect(url_for("security.index"))


@bp.post("/<rule_id>/delete")
@admin_required
def delete(rule_id: str):
    db = _db()
    cfg = _cfg()
    try:
        service.delete_rule(db, rule_id)
    except service.RuleError as exc:
        return str(exc), 404
    audit.record(
        db,
        actor=_actor(),
        action="ip_rule.delete",
        target=rule_id,
        result="allowed",
        src_ip=_src_ip(cfg),
    )
    if request.headers.get("HX-Request") == "true":
        return ""
    return redirect(url_for("security.index"))


@bp.post("/auto-block")
@admin_required
def update_auto_block():
    db = _db()
    cfg = _cfg()
    env_defaults = settings.from_config(cfg)
    enabled = "enabled" in request.form and request.form.get("enabled") not in {"", "0", "false", "off"}
    threshold = request.form.get("threshold", "")
    window_seconds = request.form.get("window_seconds", "")
    block_seconds = request.form.get("block_seconds", "")
    max_connections_per_ip = request.form.get(
        "max_connections_per_ip", str(env_defaults.max_connections_per_ip)
    )
    rate_limit_count = request.form.get(
        "rate_limit_count", str(env_defaults.rate_limit_count)
    )
    rate_limit_window_seconds = request.form.get(
        "rate_limit_window_seconds", str(env_defaults.rate_limit_window_seconds)
    )
    retry_seconds = request.form.get("retry_seconds", str(env_defaults.retry_seconds))
    try:
        saved = settings.save_auto_block_settings(
            db,
            enabled=enabled,
            threshold=threshold,
            window_seconds=window_seconds,
            block_seconds=block_seconds,
            max_connections_per_ip=max_connections_per_ip,
            rate_limit_count=rate_limit_count,
            rate_limit_window_seconds=rate_limit_window_seconds,
            retry_seconds=retry_seconds,
            updated_by=_actor(),
        )
    except service.RuleError as exc:
        return _render_index(
            settings_error=str(exc),
            settings_form={
                "enabled": enabled,
                "threshold": threshold,
                "window_seconds": window_seconds,
                "block_seconds": block_seconds,
                "max_connections_per_ip": max_connections_per_ip,
                "rate_limit_count": rate_limit_count,
                "rate_limit_window_seconds": rate_limit_window_seconds,
                "retry_seconds": retry_seconds,
            },
            status_code=400,
        )
    audit.record(
        db,
        actor=_actor(),
        action="auto_block.update",
        target="auto_block",
        result="allowed",
        src_ip=_src_ip(cfg),
        detail={
            "enabled": saved.enabled,
            "threshold": saved.threshold,
            "window_seconds": saved.window_seconds,
            "block_seconds": saved.block_seconds,
            "max_connections_per_ip": saved.max_connections_per_ip,
            "rate_limit_count": saved.rate_limit_count,
            "rate_limit_window_seconds": saved.rate_limit_window_seconds,
            "retry_seconds": saved.retry_seconds,
        },
    )
    flash("Configuración de auto-bloqueo y límites guardada.", "ok")
    return redirect(url_for("security.index"))


@bp.post("/auto-block/reset")
@admin_required
def reset_auto_block():
    db = _db()
    cfg = _cfg()
    settings.reset_auto_block_settings(db)
    audit.record(
        db,
        actor=_actor(),
        action="auto_block.reset",
        target="auto_block",
        result="allowed",
        src_ip=_src_ip(cfg),
    )
    flash("Auto-bloqueo restablecido a los valores de .env.", "ok")
    return redirect(url_for("security.index"))

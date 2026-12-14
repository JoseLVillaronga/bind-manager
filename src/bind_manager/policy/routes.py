"""Rutas de listas de IP. Solo rol admin."""

from __future__ import annotations

from flask import Blueprint, current_app, redirect, render_template, request, session, url_for

from bind_manager.audit import service as audit
from bind_manager.auth.decorators import admin_required
from bind_manager.bindings import repository as bindings_repository
from bind_manager.net import client_ip
from bind_manager.policy import repository, service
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


def _render_index(error: str | None = None, form: dict | None = None, status_code: int = 200):
    db = _db()
    cfg = _cfg()
    now = utcnow()
    rules = []
    for document in repository.list_rules(db):
        expires_at = document.get("expires_at")
        if expires_at is not None and expires_at <= now:
            continue
        rules.append({**document, "_id": str(document["_id"])})
    return (
        render_template(
            "security/index.html",
            rules=rules,
            bindings=bindings_repository.list_bindings(db),
            error=error,
            form=form or DEFAULT_FORM,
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

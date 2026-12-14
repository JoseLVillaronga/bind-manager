"""Rutas de gestión de bindings de puertos. Solo rol admin."""

from __future__ import annotations

from flask import Blueprint, current_app, redirect, render_template, request, session, url_for

from bind_manager.audit import service as audit
from bind_manager.auth.decorators import admin_required
from bind_manager.bindings import repository, service, status
from bind_manager.net import client_ip

bp = Blueprint("ports", __name__, url_prefix="/ports")

FORM_FIELDS = ("name", "local_host", "local_port", "public_host", "public_port", "note")
DEFAULT_FORM = {
    "name": "",
    "local_host": "127.0.0.1",
    "local_port": "",
    "public_host": "0.0.0.0",
    "public_port": "",
    "note": "",
}


def _db():
    return current_app.extensions["db"]


def _cfg():
    return current_app.extensions["bind_manager_config"]


def _is_htmx() -> bool:
    return request.headers.get("HX-Request") == "true"


def _stale_seconds(cfg) -> int:
    return max(status.ENGINE_STALE_SECONDS, cfg.proxy_poll_seconds * 3)


def _src_ip(cfg) -> str | None:
    return client_ip.resolve_client_ip(
        request.remote_addr, request.headers.get("X-Forwarded-For"), cfg.trusted_proxies
    )


def _actor() -> str:
    return (session.get("identity") or {}).get("username", "anonimo")


def _item(db, cfg, binding: dict) -> dict:
    engine = status.engine_info(db, stale_seconds=_stale_seconds(cfg))
    state = repository.get_binding_state(db, str(binding["_id"]))
    return {"binding": binding, "status": status.binding_status(binding, state, engine["alive"])}


def _ports_snapshot():
    db = _db()
    cfg = _cfg()
    engine = status.engine_info(db, stale_seconds=_stale_seconds(cfg))
    states = repository.list_binding_states(db)
    items = [
        {
            "binding": binding,
            "status": status.binding_status(binding, states.get(str(binding["_id"])), engine["alive"]),
        }
        for binding in repository.list_bindings(db)
    ]
    return cfg, engine, items


def _render_index(error: str | None = None, form: dict | None = None, status_code: int = 200):
    cfg, engine, items = _ports_snapshot()
    return (
        render_template(
            "ports/index.html",
            items=items,
            engine=engine,
            error=error,
            form=form or DEFAULT_FORM,
            poll_seconds=max(3, cfg.proxy_poll_seconds),
        ),
        status_code,
    )


@bp.get("")
@admin_required
def index():
    return _render_index()


@bp.get("/status")
@admin_required
def status_fragment():
    _, engine, items = _ports_snapshot()
    return render_template("ports/_status_fragment.html", engine=engine, items=items)


@bp.post("")
@admin_required
def create():
    cfg = _cfg()
    db = _db()
    form = {field: request.form.get(field, "") for field in FORM_FIELDS}
    try:
        binding = service.create_binding(
            db,
            name=form["name"],
            local_host=form["local_host"],
            local_port=form["local_port"],
            public_host=form["public_host"],
            public_port=form["public_port"],
            note=form["note"],
            created_by=_actor(),
            reserved_ports=frozenset({cfg.app_port}),
        )
    except service.BindingError as exc:
        return _render_index(error=str(exc), form=form, status_code=400)

    audit.record(
        db,
        actor=_actor(),
        action="binding.create",
        target=binding["name"],
        result="allowed",
        src_ip=_src_ip(cfg),
        detail={"public_port": binding["public_port"], "local_port": binding["local_port"]},
    )
    return redirect(url_for("ports.index"))


@bp.post("/<name>/toggle")
@admin_required
def toggle(name: str):
    db = _db()
    cfg = _cfg()
    try:
        binding = service.toggle_binding(db, name)
    except service.BindingError as exc:
        return str(exc), 404
    audit.record(
        db,
        actor=_actor(),
        action="binding.toggle",
        target=binding["name"],
        result="allowed",
        src_ip=_src_ip(cfg),
        detail={"enabled": binding.get("enabled", True)},
    )
    if _is_htmx():
        return render_template("ports/_card.html", item=_item(db, cfg, binding))
    return redirect(url_for("ports.index"))


@bp.post("/<name>/delete")
@admin_required
def delete(name: str):
    db = _db()
    cfg = _cfg()
    try:
        service.delete_binding(db, name)
    except service.BindingError as exc:
        return str(exc), 404
    audit.record(
        db,
        actor=_actor(),
        action="binding.delete",
        target=name,
        result="allowed",
        src_ip=_src_ip(cfg),
    )
    if _is_htmx():
        return ""
    return redirect(url_for("ports.index"))

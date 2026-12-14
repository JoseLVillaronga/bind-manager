"""Panel de inicio."""

from __future__ import annotations

from flask import Blueprint, current_app, render_template

from bind_manager.auth.decorators import login_required
from bind_manager.bindings import repository as bindings_repository
from bind_manager.bindings import status
from bind_manager.users import repository

bp = Blueprint("dashboard", __name__)


def _summary_context() -> dict:
    cfg = current_app.extensions["bind_manager_config"]
    db = current_app.extensions["db"]
    bindings = bindings_repository.list_bindings(db)
    states = bindings_repository.list_binding_states(db)
    engine = status.engine_info(
        db, stale_seconds=max(status.ENGINE_STALE_SECONDS, cfg.proxy_poll_seconds * 3)
    )
    listening = sum(
        1
        for binding in bindings
        if binding.get("enabled", True)
        and (states.get(str(binding["_id"])) or {}).get("listening")
    )
    return {
        "users_count": repository.count_users(db),
        "bindings_count": len(bindings),
        "bindings_listening": listening,
        "engine": engine,
    }


@bp.get("/dashboard")
@login_required
def index():
    cfg = current_app.extensions["bind_manager_config"]
    return render_template(
        "dashboard/index.html",
        **_summary_context(),
        local_nets=", ".join(str(network) for network in cfg.local_nets),
        mongo_db=cfg.mongo_db,
        poll_seconds=max(3, cfg.proxy_poll_seconds),
    )


@bp.get("/dashboard/status")
@login_required
def status_fragment():
    return render_template("dashboard/_summary.html", **_summary_context())

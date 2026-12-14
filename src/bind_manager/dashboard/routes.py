"""Panel de inicio."""

from __future__ import annotations

from flask import Blueprint, current_app, render_template

from bind_manager.auth.decorators import login_required
from bind_manager.users import repository

bp = Blueprint("dashboard", __name__)


@bp.get("/dashboard")
@login_required
def index():
    cfg = current_app.extensions["bind_manager_config"]
    db = current_app.extensions["db"]
    return render_template(
        "dashboard/index.html",
        users_count=repository.count_users(db),
        local_nets=", ".join(str(network) for network in cfg.local_nets),
        mongo_db=cfg.mongo_db,
    )

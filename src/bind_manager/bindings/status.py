"""Estado visible de bindings y del motor de proxy."""

from __future__ import annotations

from bind_manager.bindings import repository
from bind_manager.shared.clock import utcnow

ENGINE_STALE_SECONDS = 10

LABELS = {
    "published": "publicado",
    "disabled": "deshabilitado",
    "engine_down": "motor detenido",
    "pending": "pendiente",
    "error": "error",
}

TONES = {
    "published": "border-emerald-500/40 bg-emerald-950/40 text-emerald-200",
    "disabled": "border-slate-700 bg-slate-900 text-slate-400",
    "engine_down": "border-amber-500/40 bg-amber-950/40 text-amber-200",
    "pending": "border-sky-500/30 bg-sky-950/40 text-sky-200",
    "error": "border-rose-500/40 bg-rose-950/40 text-rose-200",
}


def engine_info(db, *, stale_seconds: int = ENGINE_STALE_SECONDS) -> dict:
    document = repository.get_engine_state(db)
    if not document or document.get("stopped"):
        return {
            "alive": False,
            "pid": document.get("pid") if document else None,
            "last_seen": document.get("last_seen") if document else None,
            "listening": 0,
            "total": 0,
        }
    last_seen = document.get("last_seen")
    alive = bool(last_seen and (utcnow() - last_seen).total_seconds() <= stale_seconds)
    return {
        "alive": alive,
        "pid": document.get("pid"),
        "last_seen": last_seen,
        "listening": int(document.get("listening", 0)),
        "total": int(document.get("total", 0)),
    }


def binding_status(binding: dict, state: dict | None, engine_alive: bool) -> dict:
    if not binding.get("enabled", True):
        code = "disabled"
    elif not engine_alive:
        code = "engine_down"
    elif state is None:
        code = "pending"
    elif state.get("listening"):
        code = "published"
    elif state.get("error"):
        code = "error"
    else:
        code = "pending"
    return {
        "code": code,
        "label": LABELS[code],
        "tone": TONES[code],
        "error": (state or {}).get("error"),
    }

"""Auditoría de eventos de seguridad. Colección `audit_log`."""

from __future__ import annotations

import logging

from pymongo.errors import PyMongoError

from bind_manager.shared.clock import utcnow

COLLECTION = "audit_log"
logger = logging.getLogger("bind_manager.audit")


def record(
    db,
    *,
    actor: str,
    action: str,
    target: str,
    result: str,
    src_ip: str | None = None,
    detail: dict | None = None,
) -> None:
    """Inserta una entrada de auditoría.

    WHEN MongoDB falla THEN se registra el error y la operación principal continúa:
    la auditoría es observabilidad, no un punto de fallo de autenticación.
    """
    entry = {
        "actor": actor,
        "action": action,
        "target": target,
        "result": result,
        "src_ip": src_ip,
        "created_at": utcnow(),
    }
    if detail:
        entry["detail"] = detail
    try:
        db[COLLECTION].insert_one(entry)
    except PyMongoError:
        logger.exception("audit.record fallo action=%s target=%s", action, target)

"""Contador de intentos fallidos de login, compartido entre workers.

Motivo: un diccionario en memoria no se comparte entre procesos Gunicorn.
La colección tiene índice TTL sobre `expires_at`, así que no crece sin límite.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from pymongo import ReturnDocument

from bind_manager.shared.clock import utcnow

COLLECTION = "login_attempts"


def _now(now: datetime | None) -> datetime:
    return now if now is not None else utcnow()


def is_locked(db, ip: str, now: datetime | None = None) -> bool:
    doc = db[COLLECTION].find_one({"_id": ip})
    if not doc:
        return False
    locked_until = doc.get("locked_until")
    return bool(locked_until and locked_until > _now(now))


def register_failure(
    db,
    ip: str,
    max_attempts: int,
    lockout_seconds: int,
    now: datetime | None = None,
) -> int:
    """Suma un fallo. WHEN llega a max_attempts THEN fija locked_until."""
    moment = _now(now)
    doc = db[COLLECTION].find_one_and_update(
        {"_id": ip},
        {
            "$inc": {"failures": 1},
            "$set": {"updated_at": moment, "expires_at": moment + timedelta(seconds=lockout_seconds * 4)},
        },
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    failures = int(doc.get("failures", 0))
    if failures >= max_attempts:
        db[COLLECTION].update_one(
            {"_id": ip},
            {"$set": {"locked_until": moment + timedelta(seconds=lockout_seconds)}},
        )
    return failures


def reset(db, ip: str) -> None:
    db[COLLECTION].delete_one({"_id": ip})

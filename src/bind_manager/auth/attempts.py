"""Contador de intentos fallidos de login, compartido entre workers.

Clave: '<ip>|<usuario>'. Un usuario que falla no bloquea a los demás usuarios
detrás de la misma IP (NAT). La colección tiene índice TTL sobre `expires_at`,
así que no crece sin límite.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from pymongo import ReturnDocument

from bind_manager.shared.clock import utcnow

COLLECTION = "login_attempts"


def attempt_key(ip: str | None, username: str) -> str:
    """Identidad del contador: una IP puede tener varios usuarios."""
    return f"{ip or 'sin-ip'}|{username or 'sin-usuario'}"


def _now(now: datetime | None) -> datetime:
    return now if now is not None else utcnow()


def is_locked(db, key: str, now: datetime | None = None) -> bool:
    doc = db[COLLECTION].find_one({"_id": key})
    if not doc:
        return False
    locked_until = doc.get("locked_until")
    return bool(locked_until and locked_until > _now(now))


def register_failure(
    db,
    key: str,
    max_attempts: int,
    lockout_seconds: int,
    now: datetime | None = None,
) -> int:
    """Suma un fallo. WHEN llega a max_attempts THEN fija locked_until.

    Si un bloqueo anterior ya expiró, reinicia la cuenta en este fallo.
    """
    moment = _now(now)
    expires_at = moment + timedelta(seconds=lockout_seconds * 4)
    existing = db[COLLECTION].find_one({"_id": key})
    if existing and existing.get("locked_until") and existing["locked_until"] <= moment:
        db[COLLECTION].update_one(
            {"_id": key},
            {
                "$set": {"failures": 1, "updated_at": moment, "expires_at": expires_at},
                "$unset": {"locked_until": ""},
            },
        )
        failures = 1
    else:
        doc = db[COLLECTION].find_one_and_update(
            {"_id": key},
            {
                "$inc": {"failures": 1},
                "$set": {"updated_at": moment, "expires_at": expires_at},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        failures = int(doc.get("failures", 0))
    if failures >= max_attempts:
        db[COLLECTION].update_one(
            {"_id": key},
            {"$set": {"locked_until": moment + timedelta(seconds=lockout_seconds)}},
        )
    return failures


def reset(db, key: str) -> None:
    db[COLLECTION].delete_one({"_id": key})

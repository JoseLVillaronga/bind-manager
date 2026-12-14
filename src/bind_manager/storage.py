"""Índices de MongoDB. Una sola función, idempotente."""

from __future__ import annotations


def ensure_indexes(db) -> None:
    """WHEN se llama al arrancar THEN garantiza índices; repetir no tiene efecto extra."""
    db.users.create_index("username", unique=True)
    db.audit_log.create_index([("created_at", -1)])
    db.login_attempts.create_index("expires_at", expireAfterSeconds=0)

"""Índices de MongoDB. Una sola función, idempotente."""

from __future__ import annotations


def ensure_indexes(db) -> None:
    """WHEN se llama al arrancar THEN garantiza índices; repetir no tiene efecto extra."""
    db.users.create_index("username", unique=True)
    db.port_bindings.create_index("name", unique=True)
    db.port_bindings.create_index([("protocol", 1), ("public_port", 1)], unique=True)
    db.audit_log.create_index([("created_at", -1)])
    db.login_attempts.create_index("expires_at", expireAfterSeconds=0)
    db.proxy_bindings_state.create_index([("updated_at", -1)])
    db.ip_rules.create_index(
        [("scope", 1), ("binding_name", 1), ("kind", 1), ("cidr", 1), ("source", 1)],
        unique=True,
    )
    db.ip_rules.create_index("expires_at", expireAfterSeconds=0)
    db.ip_rules.create_index([("source", 1), ("enabled", 1)])

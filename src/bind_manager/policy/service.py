"""Reglas de negocio de listas de IP."""

from __future__ import annotations

from datetime import timedelta

from pymongo.errors import DuplicateKeyError

from bind_manager.policy import models, repository
from bind_manager.policy.models import RuleError
from bind_manager.shared.clock import utcnow

MAX_EXPIRES_MINUTES = 525_600


def create_rule(
    db,
    *,
    scope: str,
    binding_name: str,
    kind: str,
    cidr: str,
    reason: str,
    expires_minutes: object,
    created_by: str,
    binding_names: set[str],
) -> dict:
    normalized_scope = (scope or "").strip().lower()
    normalized_kind = (kind or "").strip().lower()
    if normalized_scope not in models.SCOPES:
        raise RuleError("Ámbito inválido: usa global o binding.")
    if normalized_kind not in models.KINDS:
        raise RuleError("Tipo inválido: usa allow o deny.")

    normalized_binding = ""
    if normalized_scope == "binding":
        normalized_binding = (binding_name or "").strip().lower()
        if normalized_binding not in binding_names:
            raise RuleError(f"El binding '{normalized_binding}' no existe.")

    network = models.parse_network(cidr)
    normalized_reason = (reason or "").strip()
    if len(normalized_reason) > models.MAX_REASON:
        raise RuleError(f"El motivo supera {models.MAX_REASON} caracteres.")

    text = str(expires_minutes if expires_minutes is not None else "0").strip() or "0"
    try:
        minutes = int(text)
    except ValueError as exc:
        raise RuleError("Caducidad inválida: indica minutos (0 = permanente).") from exc
    if not 0 <= minutes <= MAX_EXPIRES_MINUTES:
        raise RuleError(f"La caducidad debe estar entre 0 y {MAX_EXPIRES_MINUTES} minutos.")

    now = utcnow()
    document = {
        "scope": normalized_scope,
        "binding_name": normalized_binding,
        "kind": normalized_kind,
        "cidr": str(network),
        "reason": normalized_reason,
        "source": "manual",
        "enabled": True,
        "hits": 0,
        "created_by": created_by,
        "created_at": now,
        "updated_at": now,
        "expires_at": now + timedelta(minutes=minutes) if minutes else None,
    }
    try:
        return repository.create_rule(db, document)
    except DuplicateKeyError as exc:
        raise RuleError("Ya existe una regla manual igual para ese ámbito y CIDR.") from exc


def delete_rule(db, rule_id: str) -> None:
    if not repository.delete_rule(db, rule_id):
        raise RuleError("La regla no existe.")

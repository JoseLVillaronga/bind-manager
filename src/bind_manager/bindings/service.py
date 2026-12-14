"""Reglas de negocio de bindings. Sin Flask."""

from __future__ import annotations

from pymongo.errors import DuplicateKeyError

from bind_manager.bindings import models, repository
from bind_manager.bindings.models import BindingError
from bind_manager.policy import repository as policy_repository
from bind_manager.shared.clock import utcnow

__all__ = ["BindingError", "create_binding", "delete_binding", "toggle_binding"]


def create_binding(
    db,
    *,
    name: str,
    local_host: str,
    local_port: object,
    public_host: str,
    public_port: object,
    note: str = "",
    created_by: str = "",
    reserved_ports: frozenset[int] = frozenset(),
) -> dict:
    data = models.validate_binding(
        name=name,
        local_host=local_host,
        local_port=local_port,
        public_host=public_host,
        public_port=public_port,
        note=note,
        reserved_ports=reserved_ports,
    )
    if repository.get_binding(db, data["name"]) is not None:
        raise BindingError(f"Ya existe un binding con el nombre '{data['name']}'.")
    conflict = repository.find_public_port(db, data["protocol"], data["public_port"])
    if conflict is not None:
        raise BindingError(
            f"El puerto público {data['public_port']} ya está asignado a '{conflict['name']}'."
        )

    document = {
        **data,
        "enabled": True,
        "created_by": created_by,
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    try:
        return repository.create_binding(db, document)
    except DuplicateKeyError as exc:
        raise BindingError("Conflicto de unicidad: el nombre o el puerto público ya existe.") from exc


def toggle_binding(db, name: str) -> dict:
    document = repository.get_binding(db, name)
    if document is None:
        raise BindingError(f"El binding '{name}' no existe.")
    updated = repository.set_enabled(db, name, not document.get("enabled", True))
    if updated is None:
        raise BindingError(f"El binding '{name}' no existe.")
    return updated


def delete_binding(db, name: str) -> None:
    if not repository.delete_binding(db, name):
        raise BindingError(f"El binding '{name}' no existe.")
    policy_repository.delete_rules_for_binding(db, name)

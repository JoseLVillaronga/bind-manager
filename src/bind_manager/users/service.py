"""Reglas de negocio de usuarios."""

from __future__ import annotations

import re

from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

from bind_manager.auth.identity import RESERVED_USERNAMES
from bind_manager.users import repository

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
MIN_PASSWORD_LENGTH = 12
DEFAULT_ROLE = "user"
ROLES = frozenset({"admin", "user"})


class UserError(ValueError):
    """Error de validación mostrable tal cual al administrador."""


def normalize_username(raw: str | None) -> str:
    return (raw or "").strip().lower()


def normalize_role(raw: str | None) -> str:
    return (raw or DEFAULT_ROLE).strip().lower()


def validate_role(role: str) -> None:
    if role not in ROLES:
        raise UserError("Rol inválido: usa admin o user.")


def validate_username(username: str) -> None:
    if username in RESERVED_USERNAMES:
        raise UserError("El nombre 'admin' está reservado.")
    if not USERNAME_PATTERN.match(username):
        raise UserError(
            "Usuario inválido: 3-32 caracteres, solo a-z, 0-9, punto, guion y guion bajo; "
            "debe iniciar con letra o número."
        )


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise UserError(f"Contraseña demasiado corta: mínimo {MIN_PASSWORD_LENGTH} caracteres.")


def create_user(db, *, username: str, password: str, role: str = DEFAULT_ROLE):
    normalized = normalize_username(username)
    normalized_role = normalize_role(role)
    validate_username(normalized)
    validate_role(normalized_role)
    validate_password(password or "")
    if repository.get_user(db, normalized) is not None:
        raise UserError(f"El usuario '{normalized}' ya existe.")
    try:
        return repository.create_user(
            db,
            username=normalized,
            password_hash=generate_password_hash(password),
            role=normalized_role,
        )
    except DuplicateKeyError as exc:
        raise UserError(f"El usuario '{normalized}' ya existe.") from exc


def update_user(
    db,
    username: str,
    *,
    role: str,
    password: str | None = None,
) -> dict:
    normalized = normalize_username(username)
    if normalized in RESERVED_USERNAMES:
        raise UserError("El usuario 'admin' se define por entorno y no se puede editar.")
    existing = repository.get_user(db, normalized)
    if existing is None:
        raise UserError(f"El usuario '{normalized}' no existe.")
    normalized_role = normalize_role(role)
    validate_role(normalized_role)

    password_hash = None
    if password:
        validate_password(password)
        password_hash = generate_password_hash(password)

    updated = repository.update_user(
        db,
        normalized,
        role=normalized_role,
        password_hash=password_hash,
    )
    if updated is None:
        raise UserError(f"El usuario '{normalized}' no existe.")
    return updated


def authenticate(db, username: str, password: str):
    """WHEN usuario existe, está activo y la password coincide THEN devuelve el documento.

    `None` significa credenciales inválidas. El estado `enabled` se evalúa en la
    ruta de login para dar un mensaje distinto al usuario deshabilitado.
    """
    normalized = normalize_username(username)
    if not normalized or not password:
        return None
    user = repository.get_user(db, normalized)
    if user is None:
        return None
    if not check_password_hash(user.get("password_hash", ""), password):
        return None
    return user


def toggle_enabled(db, username: str):
    normalized = normalize_username(username)
    user = repository.get_user(db, normalized)
    if user is None:
        raise UserError(f"El usuario '{normalized}' no existe.")
    return repository.set_enabled(db, normalized, not user.get("enabled", True))


def delete_user(db, username: str) -> None:
    normalized = normalize_username(username)
    if normalized in RESERVED_USERNAMES:
        raise UserError("El usuario 'admin' no se puede eliminar.")
    if not repository.delete_user(db, normalized):
        raise UserError(f"El usuario '{normalized}' no existe.")

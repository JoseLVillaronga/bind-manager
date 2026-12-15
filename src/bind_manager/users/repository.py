"""Acceso a la colección `users`. Sin reglas de negocio."""

from __future__ import annotations

from bind_manager.shared.clock import utcnow

COLLECTION = "users"


def list_users(db) -> list[dict]:
    return list(db[COLLECTION].find().sort("username", 1))


def get_user(db, username: str) -> dict | None:
    return db[COLLECTION].find_one({"username": username})


def create_user(db, *, username: str, password_hash: str, role: str = "user") -> dict:
    document = {
        "username": username,
        "password_hash": password_hash,
        "role": role,
        "enabled": True,
        "created_at": utcnow(),
        "updated_at": utcnow(),
    }
    db[COLLECTION].insert_one(document)
    return document


def set_enabled(db, username: str, enabled: bool) -> dict | None:
    db[COLLECTION].update_one(
        {"username": username},
        {"$set": {"enabled": enabled, "updated_at": utcnow()}},
    )
    return get_user(db, username)


def update_user(
    db,
    username: str,
    *,
    role: str,
    password_hash: str | None = None,
) -> dict | None:
    changes: dict[str, object] = {"role": role, "updated_at": utcnow()}
    if password_hash is not None:
        changes["password_hash"] = password_hash
    db[COLLECTION].update_one({"username": username}, {"$set": changes})
    return get_user(db, username)


def delete_user(db, username: str) -> bool:
    return db[COLLECTION].delete_one({"username": username}).deleted_count == 1


def count_users(db) -> int:
    return db[COLLECTION].count_documents({})

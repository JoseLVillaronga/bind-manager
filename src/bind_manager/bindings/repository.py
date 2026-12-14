"""Acceso a MongoDB para bindings y estado del motor."""

from __future__ import annotations

from bind_manager.shared.clock import utcnow

COLLECTION = "port_bindings"
STATE_COLLECTION = "proxy_bindings_state"
ENGINE_COLLECTION = "proxy_engine_state"
ENGINE_ID = "engine"


def list_bindings(db) -> list[dict]:
    return list(db[COLLECTION].find().sort("name", 1))


def get_binding(db, name: str) -> dict | None:
    return db[COLLECTION].find_one({"name": name})


def find_public_port(db, protocol: str, public_port: int) -> dict | None:
    return db[COLLECTION].find_one({"protocol": protocol, "public_port": public_port})


def create_binding(db, document: dict) -> dict:
    db[COLLECTION].insert_one(document)
    return document


def set_enabled(db, name: str, enabled: bool) -> dict | None:
    db[COLLECTION].update_one(
        {"name": name},
        {"$set": {"enabled": enabled, "updated_at": utcnow()}},
    )
    return get_binding(db, name)


def delete_binding(db, name: str) -> bool:
    document = get_binding(db, name)
    if document is None:
        return False
    db[COLLECTION].delete_one({"_id": document["_id"]})
    clear_binding_state(db, str(document["_id"]))
    return True


def count_bindings(db) -> int:
    return db[COLLECTION].count_documents({})


def save_binding_state(db, state: dict) -> None:
    db[STATE_COLLECTION].replace_one({"_id": state["_id"]}, state, upsert=True)


def get_binding_state(db, binding_id: str) -> dict | None:
    return db[STATE_COLLECTION].find_one({"_id": binding_id})


def list_binding_states(db) -> dict[str, dict]:
    return {str(document["_id"]): document for document in db[STATE_COLLECTION].find()}


def clear_binding_state(db, binding_id: str) -> None:
    db[STATE_COLLECTION].delete_one({"_id": binding_id})


def clear_states_except(db, keep_ids) -> None:
    db[STATE_COLLECTION].delete_many({"_id": {"$nin": list(keep_ids)}})


def clear_all_binding_states(db) -> None:
    db[STATE_COLLECTION].delete_many({})


def save_engine_state(db, state: dict) -> None:
    document = dict(state)
    document["_id"] = ENGINE_ID
    db[ENGINE_COLLECTION].replace_one({"_id": ENGINE_ID}, document, upsert=True)


def get_engine_state(db) -> dict | None:
    return db[ENGINE_COLLECTION].find_one({"_id": ENGINE_ID})

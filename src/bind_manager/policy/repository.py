"""Acceso a la colección `ip_rules`."""

from __future__ import annotations

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import UpdateOne

from bind_manager.shared.clock import utcnow

COLLECTION = "ip_rules"


def list_rules(db) -> list[dict]:
    return list(
        db[COLLECTION].find().sort([("scope", 1), ("binding_name", 1), ("kind", 1), ("cidr", 1)])
    )


def create_rule(db, document: dict) -> dict:
    db[COLLECTION].insert_one(document)
    return document


def delete_rule(db, rule_id: str) -> bool:
    try:
        object_id = ObjectId(rule_id)
    except (InvalidId, TypeError):
        return False
    return db[COLLECTION].delete_one({"_id": object_id}).deleted_count == 1


def delete_rules_for_binding(db, binding_name: str) -> int:
    return db[COLLECTION].delete_many(
        {"scope": "binding", "binding_name": binding_name}
    ).deleted_count


def increment_hits(db, deltas: dict[str, int]) -> None:
    operations = []
    for rule_id, delta in deltas.items():
        if not rule_id or delta <= 0:
            continue
        try:
            operations.append(UpdateOne({"_id": ObjectId(rule_id)}, {"$inc": {"hits": delta}}))
        except (InvalidId, TypeError):
            continue
    if operations:
        db[COLLECTION].bulk_write(operations, ordered=False)


def upsert_auto_rule(db, *, ip: str, reason: str, expires_at) -> None:
    from bind_manager.policy.models import host_network

    network = host_network(ip)
    now = utcnow()
    db[COLLECTION].update_one(
        {
            "scope": "global",
            "binding_name": "",
            "kind": "deny",
            "cidr": network,
            "source": "auto",
        },
        {
            "$set": {
                "reason": reason,
                "enabled": True,
                "expires_at": expires_at,
                "updated_at": now,
            },
            "$setOnInsert": {
                "created_at": now,
                "created_by": "proxy-engine",
                "hits": 0,
            },
        },
        upsert=True,
    )

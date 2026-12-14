"""Modelo de reglas de acceso por IP. Sin Flask ni MongoDB."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import datetime

SCOPES = frozenset({"global", "binding"})
KINDS = frozenset({"allow", "deny"})
SOURCES = frozenset({"manual", "auto"})
MAX_REASON = 200


class RuleError(ValueError):
    """Validación mostrable tal cual al administrador."""


def parse_network(raw: str | None, *, field: str = "cidr"):
    value = (raw or "").strip()
    try:
        return ipaddress.ip_network(value, strict=False)
    except ValueError as exc:
        raise RuleError(f"{field}: '{value}' no es un CIDR válido.") from exc


def host_network(ip: str) -> str:
    """Convierte una IP en su red /32 o /128."""
    address = ipaddress.ip_address(ip)
    prefix = "/32" if address.version == 4 else "/128"
    return str(ipaddress.ip_network(f"{address}{prefix}", strict=False))


@dataclass(frozen=True)
class IpRule:
    rule_id: str | None
    scope: str
    binding_name: str
    kind: str
    cidr: str
    source: str
    enabled: bool
    expires_at: datetime | None
    reason: str = ""
    hits: int = 0

    @classmethod
    def from_document(cls, document: dict) -> "IpRule":
        return cls(
            rule_id=str(document.get("_id", "")) or None,
            scope=str(document.get("scope", "global")),
            binding_name=str(document.get("binding_name", "")),
            kind=str(document.get("kind", "deny")),
            cidr=str(document.get("cidr", "")),
            source=str(document.get("source", "manual")),
            enabled=bool(document.get("enabled", True)),
            expires_at=document.get("expires_at"),
            reason=str(document.get("reason", "")),
            hits=int(document.get("hits", 0)),
        )

    @property
    def network(self):
        return ipaddress.ip_network(self.cidr, strict=False)

    def matches(self, address, binding_name: str) -> bool:
        if self.scope != "global" and self.binding_name != binding_name:
            return False
        network = self.network
        return address.version == network.version and address in network

    def is_active(self, now: datetime) -> bool:
        return self.enabled and (self.expires_at is None or self.expires_at > now)

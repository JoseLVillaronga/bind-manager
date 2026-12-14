"""Modelo y validación de bindings. Sin Flask ni MongoDB."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
PROTOCOLS = frozenset({"tcp"})
MAX_NOTE_LENGTH = 200


class BindingError(ValueError):
    """Validación mostrable tal cual al administrador."""


@dataclass(frozen=True)
class Binding:
    """Configuración operativa de un binding. Usada por el motor."""

    binding_id: str
    name: str
    local_host: str
    local_port: int
    public_host: str
    public_port: int
    protocol: str = "tcp"
    enabled: bool = True

    @classmethod
    def from_document(cls, document: dict) -> "Binding":
        try:
            return cls(
                binding_id=str(document["_id"]),
                name=str(document["name"]),
                local_host=str(document["local_host"]),
                local_port=int(document["local_port"]),
                public_host=str(document["public_host"]),
                public_port=int(document["public_port"]),
                protocol=str(document.get("protocol", "tcp")),
                enabled=bool(document.get("enabled", True)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise BindingError(f"Documento de binding inválido: {type(exc).__name__}") from exc


def normalize_name(raw: str | None) -> str:
    return (raw or "").strip().lower()


def validate_name(name: str) -> None:
    if not NAME_PATTERN.match(name):
        raise BindingError(
            "Nombre inválido: 3-32 caracteres, solo a-z, 0-9, punto, guion y guion bajo; "
            "debe iniciar con letra o número."
        )


def parse_host(raw: str | None, *, field: str) -> str:
    value = (raw or "").strip()
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise BindingError(f"{field}: '{value}' no es una IP válida.") from exc
    return str(address)


def parse_port(raw: object, *, field: str) -> int:
    text = str(raw if raw is not None else "").strip()
    try:
        value = int(text)
    except ValueError as exc:
        raise BindingError(f"{field}: '{text}' no es un número.") from exc
    if not 1 <= value <= 65535:
        raise BindingError(f"{field}: {value} está fuera del rango 1-65535.")
    return value


def validate_binding(
    *,
    name: str,
    local_host: str,
    local_port: object,
    public_host: str,
    public_port: object,
    protocol: str = "tcp",
    note: str = "",
    reserved_ports: frozenset[int] = frozenset(),
) -> dict:
    """Normaliza y valida. WHEN algo es inválido THEN lanza BindingError."""
    normalized_name = normalize_name(name)
    validate_name(normalized_name)

    normalized_protocol = (protocol or "tcp").strip().lower()
    if normalized_protocol not in PROTOCOLS:
        raise BindingError("Protocolo no soportado en esta fase: usa tcp.")

    local_host_value = parse_host(local_host, field="local_host")
    local_ip = ipaddress.ip_address(local_host_value)
    if not local_ip.is_loopback:
        raise BindingError("local_host debe ser loopback (127.0.0.1 o ::1).")

    public_host_value = parse_host(public_host, field="public_host")
    public_ip = ipaddress.ip_address(public_host_value)
    local_port_value = parse_port(local_port, field="local_port")
    public_port_value = parse_port(public_port, field="public_port")

    wildcard_covers_local = public_ip.is_unspecified and (
        public_ip.version == local_ip.version or public_ip.version == 6
    )
    if local_port_value == public_port_value and (
        local_host_value == public_host_value or wildcard_covers_local
    ):
        raise BindingError(
            "El binding apunta a sí mismo: local y público colisionan en el mismo puerto."
        )

    if public_port_value in reserved_ports:
        raise BindingError(f"El puerto público {public_port_value} está reservado por la GUI.")

    note_value = (note or "").strip()
    if len(note_value) > MAX_NOTE_LENGTH:
        raise BindingError(f"La nota supera {MAX_NOTE_LENGTH} caracteres.")

    return {
        "name": normalized_name,
        "local_host": local_host_value,
        "local_port": local_port_value,
        "public_host": public_host_value,
        "public_port": public_port_value,
        "protocol": normalized_protocol,
        "note": note_value,
    }

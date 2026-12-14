"""Resolución de la IP real del cliente.

Regla: X-Forwarded-For solo se confía si la conexión viene de un proxy listado en
TRUSTED_PROXIES. Sin esa lista, la cabecera se ignora y no se puede falsificar el
guard de red del usuario admin.
"""

from __future__ import annotations

from bind_manager.net import cidr

IPNetwork = cidr.IPNetwork


def resolve_client_ip(
    remote_addr: str | None,
    forwarded_for: str | None,
    trusted_proxies: tuple[IPNetwork, ...],
) -> str | None:
    remote = cidr.parse_ip(remote_addr)
    if remote is None:
        return None
    if not trusted_proxies or not cidr.ip_in_networks(str(remote), trusted_proxies):
        return str(remote)
    if not forwarded_for:
        return str(remote)

    for candidate in reversed([part.strip() for part in forwarded_for.split(",") if part.strip()]):
        address = cidr.parse_ip(candidate)
        if address is None:
            continue
        if not cidr.ip_in_networks(str(address), trusted_proxies):
            return str(address)
    return str(remote)

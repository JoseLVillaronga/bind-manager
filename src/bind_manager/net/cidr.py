"""Comparación de direcciones IP contra redes CIDR. Deny por defecto."""

from __future__ import annotations

import ipaddress

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_ip(value: str | None) -> IPAddress | None:
    """WHEN la entrada no es una IP válida THEN devuelve None (nunca lanza)."""
    if not value:
        return None
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def ip_in_network(value: str | None, network: IPNetwork) -> bool:
    """WHEN la IP no se puede parsear THEN devuelve False."""
    address = parse_ip(value)
    if address is None or address.version != network.version:
        return False
    return address in network


def ip_in_networks(value: str | None, networks: tuple[IPNetwork, ...]) -> bool:
    return any(ip_in_network(value, network) for network in networks)

"""Comparación de direcciones IP contra redes CIDR. Deny por defecto."""

from __future__ import annotations

import ipaddress

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_ip(value: str | None) -> IPAddress | None:
    """WHEN la entrada no es una IP válida THEN devuelve None (nunca lanza).

    Normaliza IPv4-mapped IPv6 (::ffff:a.b.c.d) a IPv4 para evitar bypass de
    reglas IPv4 cuando un listener escucha en :: (dual-stack).
    """
    if not value:
        return None
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def ip_in_network(value: str | None, network: IPNetwork) -> bool:
    """WHEN la IP no se puede parsear THEN devuelve False."""
    address = parse_ip(value)
    if address is None or address.version != network.version:
        return False
    return address in network


def ip_in_networks(value: str | None, networks: tuple[IPNetwork, ...]) -> bool:
    return any(ip_in_network(value, network) for network in networks)

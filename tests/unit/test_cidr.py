"""Comprobación de redes CIDR. Deny por defecto."""

from __future__ import annotations

import ipaddress

import pytest

from bind_manager.net.cidr import ip_in_network, ip_in_networks, parse_ip

LAN = ipaddress.ip_network("192.168.1.0/24")
V6 = ipaddress.ip_network("fd00::/64")


def test_ip_dentro_de_red():
    assert ip_in_network("192.168.1.44", LAN) is True


def test_ip_fuera_de_red():
    assert ip_in_network("192.168.2.44", LAN) is False


def test_ip_invalida_deniega():
    assert ip_in_network("no-es-ip", LAN) is False
    assert ip_in_network(None, LAN) is False
    assert ip_in_network("", LAN) is False


def test_familia_distinta_deniega():
    assert ip_in_network("192.168.1.1", V6) is False


def test_ipv6_valida():
    assert ip_in_network("fd00::5", V6) is True


def test_lista_de_redes():
    assert ip_in_networks("10.1.2.3", (LAN, ipaddress.ip_network("10.0.0.0/8"))) is True
    assert ip_in_networks("172.16.0.1", (LAN, ipaddress.ip_network("10.0.0.0/8"))) is False


@pytest.mark.parametrize("value", ["  192.168.1.9  ", "192.168.1.9"])
def test_parse_ip_limpia_espacios(value):
    assert str(parse_ip(value)) == "192.168.1.9"


def test_ipv4_mapped_ipv6_se_normaliza_a_ipv4():
    assert str(parse_ip("::ffff:192.168.1.44")) == "192.168.1.44"
    assert ip_in_network("::ffff:192.168.1.44", LAN) is True
    assert ip_in_network("::ffff:192.168.2.44", LAN) is False

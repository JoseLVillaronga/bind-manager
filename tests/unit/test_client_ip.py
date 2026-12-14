"""Resolución de IP real: X-Forwarded-For solo desde proxies fiables."""

from __future__ import annotations

import ipaddress

from bind_manager.net.client_ip import resolve_client_ip

TRUSTED = (ipaddress.ip_network("10.0.0.0/24"),)


def test_sin_proxies_fiables_ignora_cabecera():
    assert resolve_client_ip("192.168.1.10", "203.0.113.9", ()) == "192.168.1.10"


def test_remote_no_fiable_ignora_cabecera():
    assert resolve_client_ip("192.168.1.10", "203.0.113.9", TRUSTED) == "192.168.1.10"


def test_proxy_fiable_usa_ip_de_cliente():
    assert resolve_client_ip("10.0.0.2", "203.0.113.9", TRUSTED) == "203.0.113.9"


def test_cadena_toma_el_primer_no_fiable_por_la_derecha():
    chain = "198.51.100.7, 10.0.0.2"
    assert resolve_client_ip("10.0.0.3", chain, TRUSTED) == "198.51.100.7"


def test_cadena_con_basura_ignora_entradas_invalidas():
    chain = "no-es-ip, 198.51.100.7"
    assert resolve_client_ip("10.0.0.2", chain, TRUSTED) == "198.51.100.7"


def test_cadena_solo_proxies_fiables_devuelve_remote():
    assert resolve_client_ip("10.0.0.2", "10.0.0.3", TRUSTED) == "10.0.0.2"


def test_remote_ilegible_devuelve_none():
    assert resolve_client_ip(None, "203.0.113.9", TRUSTED) is None
    assert resolve_client_ip("basura", None, TRUSTED) is None

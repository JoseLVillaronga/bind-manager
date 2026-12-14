"""Validación del modelo de bindings."""

from __future__ import annotations

import pytest

from bind_manager.bindings.models import Binding, BindingError, validate_binding


def build(**overrides):
    data = {
        "name": "web-interna",
        "local_host": "127.0.0.1",
        "local_port": "8000",
        "public_host": "0.0.0.0",
        "public_port": "18080",
    }
    data.update(overrides)
    return validate_binding(**data)


def test_binding_valido_normaliza():
    data = build(name="Web-Interna ", local_port="8000", public_port="18080")
    assert data["name"] == "web-interna"
    assert data["local_port"] == 8000
    assert data["public_port"] == 18080
    assert data["protocol"] == "tcp"


@pytest.mark.parametrize("name", ["ab", "-mal", "con espacio", "MAYUS!s"])
def test_nombre_invalido(name):
    with pytest.raises(BindingError, match="Nombre inválido"):
        build(name=name)


@pytest.mark.parametrize("port", ["0", "65536", "abc", "-1"])
def test_puerto_invalido(port):
    with pytest.raises(BindingError):
        build(local_port=port)


def test_host_invalido():
    with pytest.raises(BindingError, match="local_host"):
        build(local_host="localhost")
    with pytest.raises(BindingError, match="public_host"):
        build(public_host="no-es-ip")


def test_local_host_debe_ser_loopback():
    with pytest.raises(BindingError, match="loopback"):
        build(local_host="192.168.1.50")


def test_ipv6_loopback_valida():
    data = build(local_host="::1", public_host="::")
    assert data["local_host"] == "::1"
    assert data["public_host"] == "::"


def test_binding_no_puede_apuntar_a_si_mismo():
    with pytest.raises(BindingError, match="sí mismo"):
        build(local_host="127.0.0.1", public_host="127.0.0.1", local_port="9000", public_port="9000")


@pytest.mark.parametrize(
    ("local_host", "public_host"),
    [
        ("127.0.0.1", "0.0.0.0"),
        ("::1", "::"),
        ("127.0.0.1", "::"),
    ],
)
def test_binding_wildcard_en_mismo_puerto_rechazado(local_host, public_host):
    with pytest.raises(BindingError, match="sí mismo"):
        build(local_host=local_host, public_host=public_host, local_port="9000", public_port="9000")


def test_binding_mismo_puerto_en_ip_especifica_permitido():
    data = build(local_host="127.0.0.1", public_host="192.168.1.10", local_port="9000", public_port="9000")
    assert data["public_host"] == "192.168.1.10"
    assert data["public_port"] == 9000


def test_puerto_reservado():
    with pytest.raises(BindingError, match="reservado"):
        build(public_port="8080", reserved_ports=frozenset({8080}))


def test_nota_demasiado_larga():
    with pytest.raises(BindingError, match="nota"):
        build(note="x" * 201)


def test_protocolo_no_soportado():
    with pytest.raises(BindingError, match="Protocolo"):
        build(protocol="udp")


def test_from_document():
    binding = Binding.from_document(
        {
            "_id": "abc",
            "name": "web",
            "local_host": "127.0.0.1",
            "local_port": 8000,
            "public_host": "0.0.0.0",
            "public_port": 18080,
            "protocol": "tcp",
            "enabled": True,
        }
    )
    assert binding.binding_id == "abc"
    assert binding.public_port == 18080


def test_from_document_invalido():
    with pytest.raises(BindingError):
        Binding.from_document({"name": "incompleto"})

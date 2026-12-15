"""Validación del entorno: fallo rápido y mensajes accionables."""

from __future__ import annotations

import pytest

from bind_manager.config import ConfigError, load_config

BASE_ENV = {
    "APP_PORT": "8080",
    "APP_ADMIN_PASS": "AdminPassDePrueba!",
    "APP_SECRET_KEY": "x" * 48,
    "LOCAL_NET": "192.168.1.0/24",
    "MONGO_USER": "bindmanager",
    "MONGO_PASS": "p@ss:word",
    "MONGO_HOST": "mongo",
    "MONGO_DB": "bind_manager",
}


def env(**overrides):
    data = dict(BASE_ENV)
    data.update(overrides)
    for key, value in overrides.items():
        if value is None:
            data.pop(key, None)
    return data


def test_config_valida_campos_y_defaults():
    cfg = load_config(env())
    assert cfg.app_port == 8080
    assert cfg.app_bind_host == "0.0.0.0"
    assert str(cfg.local_nets[0]) == "192.168.1.0/24"
    assert cfg.trusted_proxies == ()
    assert cfg.login_max_attempts == 5
    assert cfg.login_lockout_seconds == 900
    assert cfg.cookie_secure is False
    assert cfg.proxy_poll_seconds == 2
    assert cfg.proxy_connect_timeout == 5
    assert cfg.proxy_max_connections == 100
    assert cfg.proxy_max_connections_per_ip == 20
    assert cfg.proxy_rate_limit_count == 40
    assert cfg.proxy_rate_limit_window_seconds == 10
    assert cfg.proxy_retry_seconds == 30
    assert cfg.auto_block_enabled is True
    assert cfg.auto_block_threshold == 10
    assert cfg.auto_block_window_seconds == 60
    assert cfg.auto_block_seconds == 900
    assert cfg.session_cookie_name == "bind_manager_8080_session"


def test_auto_block_threshold_invalido_falla():
    with pytest.raises(ConfigError, match="AUTO_BLOCK_THRESHOLD"):
        load_config(env(AUTO_BLOCK_THRESHOLD="2"))


def test_nombre_cookie_configurable():
    cfg = load_config(env(APP_SESSION_COOKIE_NAME="mi_gui_9000"))
    assert cfg.session_cookie_name == "mi_gui_9000"


def test_nombre_cookie_invalido_falla():
    with pytest.raises(ConfigError, match="APP_SESSION_COOKIE_NAME"):
        load_config(env(APP_SESSION_COOKIE_NAME="cookie con espacios"))


def test_proxy_poll_invalido_falla():
    with pytest.raises(ConfigError, match="PROXY_POLL_SECONDS"):
        load_config(env(PROXY_POLL_SECONDS="0"))


def test_local_net_admite_lista_cidr():
    cfg = load_config(env(LOCAL_NET="192.168.1.0/24, 10.0.0.0/8"))
    assert [str(network) for network in cfg.local_nets] == ["192.168.1.0/24", "10.0.0.0/8"]


def test_uri_mongo_escapa_credenciales_y_anade_puerto():
    cfg = load_config(env())
    assert cfg.mongo_uri.startswith("mongodb://bindmanager:p%40ss%3Aword@mongo:27017/")
    assert "authSource=admin" in cfg.mongo_uri


def test_uri_mongo_respeta_puerto_explicito():
    cfg = load_config(env(MONGO_HOST="10.1.2.3:27018"))
    assert "@10.1.2.3:27018/" in cfg.mongo_uri


def test_uri_mongo_rechaza_esquema():
    with pytest.raises(ConfigError, match="MONGO_HOST"):
        load_config(env(MONGO_HOST="mongodb://mongo:27017"))


@pytest.mark.parametrize(
    ("key", "match"),
    [
        ("APP_SECRET_KEY", "APP_SECRET_KEY"),
        ("APP_ADMIN_PASS", "APP_ADMIN_PASS"),
        ("LOCAL_NET", "LOCAL_NET"),
        ("MONGO_USER", "MONGO_USER"),
        ("MONGO_DB", "MONGO_DB"),
    ],
)
def test_campos_obligatorios_fallan_con_nombre_exacto(key, match):
    with pytest.raises(ConfigError, match=match):
        load_config(env(**{key: None}))


def test_secret_key_corta_falla():
    with pytest.raises(ConfigError, match="mínimo 32"):
        load_config(env(APP_SECRET_KEY="corta"))


def test_local_net_invalida_falla():
    with pytest.raises(ConfigError, match="CIDR"):
        load_config(env(LOCAL_NET="no-es-red"))


def test_puerto_no_numerico_falla():
    with pytest.raises(ConfigError, match="APP_PORT"):
        load_config(env(APP_PORT="ocho"))


def test_puerto_fuera_de_rango_falla():
    with pytest.raises(ConfigError, match="rango"):
        load_config(env(APP_PORT="70000"))


def test_booleano_invalido_falla():
    with pytest.raises(ConfigError, match="APP_COOKIE_SECURE"):
        load_config(env(APP_COOKIE_SECURE="quizas"))


def test_trusted_proxies_lista_cidr():
    cfg = load_config(env(TRUSTED_PROXIES="10.0.0.0/8, 192.168.0.0/16"))
    assert len(cfg.trusted_proxies) == 2
    assert str(cfg.trusted_proxies[1]) == "192.168.0.0/16"


def test_trusted_proxies_invalido_falla():
    with pytest.raises(ConfigError, match="TRUSTED_PROXIES"):
        load_config(env(TRUSTED_PROXIES="10.0.0.0/8,no"))


def test_limites_por_ip_configurables_y_validados():
    cfg = load_config(
        env(
            PROXY_MAX_CONNECTIONS_PER_IP="0",
            PROXY_RATE_LIMIT_COUNT="0",
            PROXY_RATE_LIMIT_WINDOW_SECONDS="30",
        )
    )
    assert cfg.proxy_max_connections_per_ip == 0
    assert cfg.proxy_rate_limit_count == 0
    assert cfg.proxy_rate_limit_window_seconds == 30

    with pytest.raises(ConfigError, match="PROXY_MAX_CONNECTIONS_PER_IP"):
        load_config(env(PROXY_MAX_CONNECTIONS_PER_IP="-1"))
    with pytest.raises(ConfigError, match="PROXY_RATE_LIMIT_WINDOW_SECONDS"):
        load_config(env(PROXY_RATE_LIMIT_WINDOW_SECONDS="0"))

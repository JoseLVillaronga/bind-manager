"""Carga y validación determinista del entorno.

WHEN falta un campo obligatorio o su valor es inválido
THEN `load_config` lanza ConfigError y el mensaje nombra el campo y la acción.

Ningún módulo del proyecto lee `os.environ` directamente: `get_config()` es la
única puerta de entrada de configuración.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
from urllib.parse import quote_plus

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MONGO_PORT = 27017
DEFAULT_MONGO_AUTH_SOURCE = "admin"
MIN_SECRET_KEY_LENGTH = 32
MIN_ADMIN_PASSWORD_LENGTH = 8

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


class ConfigError(RuntimeError):
    """Entorno inválido. El mensaje indica el campo exacto y cómo corregirlo."""


@dataclass(frozen=True)
class Config:
    """Configuración inmutable y ya validada."""

    app_bind_host: str
    app_port: int
    app_secret_key: str
    session_cookie_name: str
    admin_password: str
    local_nets: tuple[IPNetwork, ...]
    trusted_proxies: tuple[IPNetwork, ...]
    mongo_uri: str
    mongo_db: str
    cookie_secure: bool
    login_max_attempts: int
    login_lockout_seconds: int
    proxy_poll_seconds: int
    proxy_connect_timeout: int
    proxy_max_connections: int
    proxy_max_connections_per_ip: int
    proxy_rate_limit_count: int
    proxy_rate_limit_window_seconds: int
    proxy_retry_seconds: int
    auto_block_enabled: bool
    auto_block_threshold: int
    auto_block_window_seconds: int
    auto_block_seconds: int


def _required(env: Mapping[str, str], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        raise ConfigError(f"{key}: falta en el entorno. Añade {key} a .env (ver .env.example).")
    return value


def _integer(env: Mapping[str, str], key: str, default: int, minimum: int, maximum: int) -> int:
    raw = (env.get(key) or "").strip() or str(default)
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key}: '{raw}' no es un entero.") from exc
    if not minimum <= value <= maximum:
        raise ConfigError(f"{key}: {value} está fuera del rango [{minimum}, {maximum}].")
    return value


def _boolean(env: Mapping[str, str], key: str, default: bool = False) -> bool:
    raw = (env.get(key) or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{key}: '{raw}' no es booleano (usa true o false).")


def _network(key: str, value: str) -> IPNetwork:
    try:
        return ipaddress.ip_network(value, strict=False)
    except ValueError as exc:
        raise ConfigError(f"{key}: '{value}' no es un CIDR válido (ejemplo: 192.168.1.0/24).") from exc


def _networks(key: str, raw: str) -> tuple[IPNetwork, ...]:
    items = [part.strip() for part in raw.split(",") if part.strip()]
    return tuple(_network(key, item) for item in items)


def _mongo_uri(env: Mapping[str, str]) -> str:
    user = _required(env, "MONGO_USER")
    password = _required(env, "MONGO_PASS")
    host = _required(env, "MONGO_HOST")
    auth_source = (env.get("MONGO_AUTH_SOURCE") or DEFAULT_MONGO_AUTH_SOURCE).strip() or DEFAULT_MONGO_AUTH_SOURCE
    if "://" in host:
        raise ConfigError("MONGO_HOST: usa solo host[:puerto], sin esquema mongodb://.")
    if ":" not in host:
        host = f"{host}:{DEFAULT_MONGO_PORT}"
    return (
        f"mongodb://{quote_plus(user)}:{quote_plus(password)}@{host}/"
        f"?authSource={quote_plus(auth_source)}"
    )


def load_config(env: Mapping[str, str] | None = None) -> Config:
    """Valida y construye Config. `env=None` usa os.environ (ya cargado desde .env)."""
    source = os.environ if env is None else env

    secret_key = _required(source, "APP_SECRET_KEY")
    if len(secret_key) < MIN_SECRET_KEY_LENGTH:
        raise ConfigError(
            f"APP_SECRET_KEY: longitud {len(secret_key)}; mínimo {MIN_SECRET_KEY_LENGTH} caracteres."
        )

    admin_password = _required(source, "APP_ADMIN_PASS")
    if len(admin_password) < MIN_ADMIN_PASSWORD_LENGTH:
        raise ConfigError(
            f"APP_ADMIN_PASS: longitud {len(admin_password)}; mínimo {MIN_ADMIN_PASSWORD_LENGTH} caracteres."
        )

    local_net_raw = _required(source, "LOCAL_NET")
    trusted_raw = (source.get("TRUSTED_PROXIES") or "").strip()
    app_port = _integer(source, "APP_PORT", 8080, 1, 65535)
    session_cookie_name = (
        source.get("APP_SESSION_COOKIE_NAME") or f"bind_manager_{app_port}_session"
    ).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session_cookie_name):
        raise ConfigError(
            "APP_SESSION_COOKIE_NAME: usa solo letras, números, guion y guion bajo."
        )

    return Config(
        app_bind_host=(source.get("APP_BIND_HOST") or "0.0.0.0").strip() or "0.0.0.0",
        app_port=app_port,
        app_secret_key=secret_key,
        session_cookie_name=session_cookie_name,
        admin_password=admin_password,
        local_nets=_networks("LOCAL_NET", local_net_raw),
        trusted_proxies=_networks("TRUSTED_PROXIES", trusted_raw),
        mongo_uri=_mongo_uri(source),
        mongo_db=_required(source, "MONGO_DB"),
        cookie_secure=_boolean(source, "APP_COOKIE_SECURE"),
        login_max_attempts=_integer(source, "LOGIN_MAX_ATTEMPTS", 5, 1, 100),
        login_lockout_seconds=_integer(source, "LOGIN_LOCKOUT_SECONDS", 900, 30, 86400),
        proxy_poll_seconds=_integer(source, "PROXY_POLL_SECONDS", 2, 1, 60),
        proxy_connect_timeout=_integer(source, "PROXY_CONNECT_TIMEOUT", 5, 1, 60),
        proxy_max_connections=_integer(source, "PROXY_MAX_CONNECTIONS", 100, 1, 10000),
        proxy_max_connections_per_ip=_integer(source, "PROXY_MAX_CONNECTIONS_PER_IP", 20, 0, 10000),
        proxy_rate_limit_count=_integer(source, "PROXY_RATE_LIMIT_COUNT", 40, 0, 10000),
        proxy_rate_limit_window_seconds=_integer(
            source, "PROXY_RATE_LIMIT_WINDOW_SECONDS", 10, 1, 3600
        ),
        proxy_retry_seconds=_integer(source, "PROXY_RETRY_SECONDS", 30, 5, 3600),
        auto_block_enabled=_boolean(source, "AUTO_BLOCK_ENABLED", True),
        auto_block_threshold=_integer(source, "AUTO_BLOCK_THRESHOLD", 10, 3, 1000),
        auto_block_window_seconds=_integer(source, "AUTO_BLOCK_WINDOW_SECONDS", 60, 10, 3600),
        auto_block_seconds=_integer(source, "AUTO_BLOCK_SECONDS", 900, 60, 86400),
    )


def get_config() -> Config:
    """Carga `.env` (si existe) y valida el entorno. Fallo rápido si algo falta."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return load_config(os.environ)

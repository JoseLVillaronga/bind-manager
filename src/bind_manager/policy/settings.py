"""Configuración persistente de auto-bloqueo y límites por IP (`policy_settings`).

WHEN no existe documento en MongoDB THEN se usan los valores cargados desde `.env`.
WHEN se guarda desde la GUI THEN MongoDB prevalece y el proxy-engine los aplica
en su siguiente ciclo de reconciliación sin reiniciar el servicio.
"""

from __future__ import annotations

from dataclasses import dataclass

from bind_manager.policy.models import RuleError
from bind_manager.shared.clock import utcnow

COLLECTION = "policy_settings"
DOC_ID = "auto_block"

THRESHOLD_MIN, THRESHOLD_MAX = 3, 1000
WINDOW_MIN, WINDOW_MAX = 10, 3600
BLOCK_SECONDS_MIN, BLOCK_SECONDS_MAX = 60, 86400
MAX_CONN_PER_IP_MIN, MAX_CONN_PER_IP_MAX = 0, 10000
RATE_LIMIT_COUNT_MIN, RATE_LIMIT_COUNT_MAX = 0, 10000
RATE_LIMIT_WINDOW_MIN, RATE_LIMIT_WINDOW_MAX = 1, 3600
RETRY_SECONDS_MIN, RETRY_SECONDS_MAX = 5, 3600


@dataclass(frozen=True)
class AutoBlockSettings:
    enabled: bool
    threshold: int
    window_seconds: int
    block_seconds: int
    max_connections_per_ip: int = 20
    rate_limit_count: int = 40
    rate_limit_window_seconds: int = 10
    retry_seconds: int = 30
    source: str = "env"


def from_config(cfg) -> AutoBlockSettings:
    return AutoBlockSettings(
        enabled=bool(cfg.auto_block_enabled),
        threshold=int(cfg.auto_block_threshold),
        window_seconds=int(cfg.auto_block_window_seconds),
        block_seconds=int(cfg.auto_block_seconds),
        max_connections_per_ip=int(cfg.proxy_max_connections_per_ip),
        rate_limit_count=int(cfg.proxy_rate_limit_count),
        rate_limit_window_seconds=int(cfg.proxy_rate_limit_window_seconds),
        retry_seconds=int(cfg.proxy_retry_seconds),
        source="env",
    )


def _parse_int(raw: object, *, label: str, minimum: int, maximum: int) -> int:
    text = str(raw if raw is not None else "").strip()
    try:
        value = int(text)
    except ValueError as exc:
        raise RuleError(f"{label}: '{text}' no es un entero.") from exc
    if not minimum <= value <= maximum:
        raise RuleError(f"{label}: {value} está fuera del rango [{minimum}, {maximum}].")
    return value


def _parse_bool(raw: object) -> bool:
    if isinstance(raw, bool):
        return raw
    text = str(raw if raw is not None else "").strip().lower()
    return text in {"1", "true", "yes", "on"}


def _from_defaults(defaults: AutoBlockSettings) -> AutoBlockSettings:
    return AutoBlockSettings(
        enabled=defaults.enabled,
        threshold=defaults.threshold,
        window_seconds=defaults.window_seconds,
        block_seconds=defaults.block_seconds,
        max_connections_per_ip=defaults.max_connections_per_ip,
        rate_limit_count=defaults.rate_limit_count,
        rate_limit_window_seconds=defaults.rate_limit_window_seconds,
        retry_seconds=defaults.retry_seconds,
        source="env",
    )


def resolve_auto_block_settings(db, defaults: AutoBlockSettings) -> AutoBlockSettings:
    document = db[COLLECTION].find_one({"_id": DOC_ID})
    if not document:
        return _from_defaults(defaults)
    try:
        return AutoBlockSettings(
            enabled=bool(document.get("enabled", defaults.enabled)),
            threshold=_parse_int(
                document.get("threshold", defaults.threshold),
                label="AUTO_BLOCK_THRESHOLD",
                minimum=THRESHOLD_MIN,
                maximum=THRESHOLD_MAX,
            ),
            window_seconds=_parse_int(
                document.get("window_seconds", defaults.window_seconds),
                label="AUTO_BLOCK_WINDOW_SECONDS",
                minimum=WINDOW_MIN,
                maximum=WINDOW_MAX,
            ),
            block_seconds=_parse_int(
                document.get("block_seconds", defaults.block_seconds),
                label="AUTO_BLOCK_SECONDS",
                minimum=BLOCK_SECONDS_MIN,
                maximum=BLOCK_SECONDS_MAX,
            ),
            max_connections_per_ip=_parse_int(
                document.get("max_connections_per_ip", defaults.max_connections_per_ip),
                label="PROXY_MAX_CONNECTIONS_PER_IP",
                minimum=MAX_CONN_PER_IP_MIN,
                maximum=MAX_CONN_PER_IP_MAX,
            ),
            rate_limit_count=_parse_int(
                document.get("rate_limit_count", defaults.rate_limit_count),
                label="PROXY_RATE_LIMIT_COUNT",
                minimum=RATE_LIMIT_COUNT_MIN,
                maximum=RATE_LIMIT_COUNT_MAX,
            ),
            rate_limit_window_seconds=_parse_int(
                document.get("rate_limit_window_seconds", defaults.rate_limit_window_seconds),
                label="PROXY_RATE_LIMIT_WINDOW_SECONDS",
                minimum=RATE_LIMIT_WINDOW_MIN,
                maximum=RATE_LIMIT_WINDOW_MAX,
            ),
            retry_seconds=_parse_int(
                document.get("retry_seconds", defaults.retry_seconds),
                label="PROXY_RETRY_SECONDS",
                minimum=RETRY_SECONDS_MIN,
                maximum=RETRY_SECONDS_MAX,
            ),
            source="db",
        )
    except RuleError:
        return _from_defaults(defaults)


def save_auto_block_settings(
    db,
    *,
    enabled: object,
    threshold: object,
    window_seconds: object,
    block_seconds: object,
    max_connections_per_ip: object = 20,
    rate_limit_count: object = 40,
    rate_limit_window_seconds: object = 10,
    retry_seconds: object = 30,
    updated_by: str,
) -> AutoBlockSettings:
    enabled_val = _parse_bool(enabled)
    threshold_val = _parse_int(
        threshold,
        label="AUTO_BLOCK_THRESHOLD",
        minimum=THRESHOLD_MIN,
        maximum=THRESHOLD_MAX,
    )
    window_val = _parse_int(
        window_seconds,
        label="AUTO_BLOCK_WINDOW_SECONDS",
        minimum=WINDOW_MIN,
        maximum=WINDOW_MAX,
    )
    block_val = _parse_int(
        block_seconds,
        label="AUTO_BLOCK_SECONDS",
        minimum=BLOCK_SECONDS_MIN,
        maximum=BLOCK_SECONDS_MAX,
    )
    max_conn_val = _parse_int(
        max_connections_per_ip,
        label="PROXY_MAX_CONNECTIONS_PER_IP",
        minimum=MAX_CONN_PER_IP_MIN,
        maximum=MAX_CONN_PER_IP_MAX,
    )
    rate_count_val = _parse_int(
        rate_limit_count,
        label="PROXY_RATE_LIMIT_COUNT",
        minimum=RATE_LIMIT_COUNT_MIN,
        maximum=RATE_LIMIT_COUNT_MAX,
    )
    rate_window_val = _parse_int(
        rate_limit_window_seconds,
        label="PROXY_RATE_LIMIT_WINDOW_SECONDS",
        minimum=RATE_LIMIT_WINDOW_MIN,
        maximum=RATE_LIMIT_WINDOW_MAX,
    )
    retry_val = _parse_int(
        retry_seconds,
        label="PROXY_RETRY_SECONDS",
        minimum=RETRY_SECONDS_MIN,
        maximum=RETRY_SECONDS_MAX,
    )
    db[COLLECTION].replace_one(
        {"_id": DOC_ID},
        {
            "_id": DOC_ID,
            "enabled": enabled_val,
            "threshold": threshold_val,
            "window_seconds": window_val,
            "block_seconds": block_val,
            "max_connections_per_ip": max_conn_val,
            "rate_limit_count": rate_count_val,
            "rate_limit_window_seconds": rate_window_val,
            "retry_seconds": retry_val,
            "updated_by": updated_by,
            "updated_at": utcnow(),
        },
        upsert=True,
    )
    return AutoBlockSettings(
        enabled=enabled_val,
        threshold=threshold_val,
        window_seconds=window_val,
        block_seconds=block_val,
        max_connections_per_ip=max_conn_val,
        rate_limit_count=rate_count_val,
        rate_limit_window_seconds=rate_window_val,
        retry_seconds=retry_val,
        source="db",
    )


def reset_auto_block_settings(db) -> bool:
    return db[COLLECTION].delete_one({"_id": DOC_ID}).deleted_count == 1

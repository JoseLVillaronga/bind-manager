"""Entrada del motor: python -m bind_manager.proxy."""

from __future__ import annotations

import asyncio
import logging

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from bind_manager.config import get_config
from bind_manager.proxy.engine import ProxyEngine
from bind_manager.storage import ensure_indexes


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    cfg = get_config()
    client = MongoClient(cfg.mongo_uri, serverSelectionTimeoutMS=3000, appname="bind-manager-proxy")
    db = client[cfg.mongo_db]
    try:
        ensure_indexes(db)
    except PyMongoError:
        logging.getLogger("bind_manager.proxy").warning(
            "storage.indexes omitidos al iniciar proxy-engine: MongoDB no disponible"
        )
    engine = ProxyEngine(
        db,
        poll_seconds=cfg.proxy_poll_seconds,
        connect_timeout=cfg.proxy_connect_timeout,
        max_connections=cfg.proxy_max_connections,
        max_connections_per_ip=cfg.proxy_max_connections_per_ip,
        rate_limit_count=cfg.proxy_rate_limit_count,
        rate_limit_window_seconds=cfg.proxy_rate_limit_window_seconds,
        retry_seconds=cfg.proxy_retry_seconds,
        auto_block_enabled=cfg.auto_block_enabled,
        auto_block_threshold=cfg.auto_block_threshold,
        auto_block_window_seconds=cfg.auto_block_window_seconds,
        auto_block_seconds=cfg.auto_block_seconds,
    )
    try:
        asyncio.run(engine.run())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

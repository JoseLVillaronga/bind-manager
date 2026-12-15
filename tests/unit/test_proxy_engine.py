"""Motor de proxy: reconciliación contra MongoDB."""

from __future__ import annotations

import asyncio
import socket

from bind_manager.proxy.engine import ProxyEngine


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_engine_arranca_y_detiene_bindings(db):
    public_port = _free_port()
    inserted = db.port_bindings.insert_one(
        {
            "name": "echo",
            "local_host": "127.0.0.1",
            "local_port": _free_port(),
            "public_host": "127.0.0.1",
            "public_port": public_port,
            "protocol": "tcp",
            "enabled": True,
        }
    )
    binding_id = str(inserted.inserted_id)

    async def scenario():
        engine = ProxyEngine(db, poll_seconds=1)
        await engine.reconcile_once()
        assert list(engine.listeners) == [binding_id]

        state = db.proxy_bindings_state.find_one({"_id": binding_id})
        assert state is not None
        assert state["listening"] is True
        assert state["error"] is None

        engine_state = db.proxy_engine_state.find_one({"_id": "engine"})
        assert engine_state["listening"] == 1
        assert engine_state["total"] == 1

        db.port_bindings.update_one({"_id": inserted.inserted_id}, {"$set": {"enabled": False}})
        await engine.reconcile_once()
        assert engine.listeners == {}
        assert db.proxy_bindings_state.find_one({"_id": binding_id}) is None

        await engine.shutdown()
        stopped = db.proxy_engine_state.find_one({"_id": "engine"})
        assert stopped["stopped"] is True
        assert stopped["listening"] == 0

    asyncio.run(scenario())


def test_auto_bloqueo_persiste_regla(db):
    async def scenario():
        engine = ProxyEngine(
            db,
            poll_seconds=1,
            auto_block_enabled=True,
            auto_block_threshold=2,
            auto_block_window_seconds=60,
            auto_block_seconds=900,
        )
        assert engine.policy.register_failure("203.0.113.9") is False
        assert engine.policy.register_failure("203.0.113.9") is True

        await engine.reconcile_once()
        rule = db.ip_rules.find_one({"source": "auto", "cidr": "203.0.113.9/32"})
        assert rule is not None
        assert rule["kind"] == "deny"
        assert rule["expires_at"] is not None
        assert engine.policy.evaluate("203.0.113.9", "web").allowed is False

        await engine.shutdown()

    asyncio.run(scenario())


def test_engine_registra_error_de_bind(db):
    occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    occupied.bind(("127.0.0.1", 0))
    occupied.listen()
    port = int(occupied.getsockname()[1])
    inserted = db.port_bindings.insert_one(
        {
            "name": "ocupado",
            "local_host": "127.0.0.1",
            "local_port": _free_port(),
            "public_host": "127.0.0.1",
            "public_port": port,
            "protocol": "tcp",
            "enabled": True,
        }
    )
    binding_id = str(inserted.inserted_id)

    async def scenario():
        engine = ProxyEngine(db, poll_seconds=1, retry_seconds=60)
        await engine.reconcile_once()
        assert engine.listeners == {}
        state = db.proxy_bindings_state.find_one({"_id": binding_id})
        assert state is not None
        assert state["listening"] is False
        error = state["error"].lower()
        assert "address already in use" in error or "errno 98" in error
        await engine.shutdown()

    try:
        asyncio.run(scenario())
    finally:
        occupied.close()


def test_engine_asegura_indices_en_mongo(db):
    async def scenario():
        engine = ProxyEngine(db, poll_seconds=1)
        await engine.reconcile_once()
        assert "expires_at_1" in db.ip_rules.index_information()
        assert "name_1" in db.port_bindings.index_information()
        await engine.shutdown()

    asyncio.run(scenario())


def test_engine_delega_mongo_a_to_thread(db, monkeypatch):
    calls: list[str] = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func, *args, **kwargs):
        calls.append(getattr(func, "__name__", str(func)))
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", spy_to_thread)

    async def scenario():
        engine = ProxyEngine(db, poll_seconds=1)
        await engine.reconcile_once()
        await engine.shutdown()

    asyncio.run(scenario())
    assert "_sync_flush_and_fetch" in calls
    assert "_sync_persist_states" in calls
    assert "_sync_shutdown_state" in calls


def test_engine_aplica_auto_block_desde_bd_sobre_env(db):
    from bind_manager.policy import settings as policy_settings

    inserted = db.port_bindings.insert_one(
        {
            "name": "live-limit",
            "local_host": "127.0.0.1",
            "local_port": _free_port(),
            "public_host": "127.0.0.1",
            "public_port": _free_port(),
            "protocol": "tcp",
            "enabled": True,
        }
    )
    binding_id = str(inserted.inserted_id)

    async def scenario():
        engine = ProxyEngine(
            db,
            poll_seconds=1,
            max_connections_per_ip=20,
            rate_limit_count=40,
            rate_limit_window_seconds=10,
            retry_seconds=30,
            auto_block_enabled=True,
            auto_block_threshold=10,
            auto_block_window_seconds=60,
            auto_block_seconds=900,
        )
        await engine.reconcile_once()
        assert engine.policy.auto_block_enabled is True
        assert engine.policy.auto_block_threshold == 10
        assert engine.policy.auto_block_window_seconds == 60
        assert engine.policy.auto_block_seconds == 900
        assert engine.policy.rate_limit_count == 40
        assert engine.policy.rate_limit_window_seconds == 10
        assert engine.max_connections_per_ip == 20
        assert engine.retry_seconds == 30
        assert engine.listeners[binding_id].max_connections_per_ip == 20

        policy_settings.save_auto_block_settings(
            db,
            enabled=False,
            threshold=5,
            window_seconds=30,
            block_seconds=300,
            max_connections_per_ip=12,
            rate_limit_count=25,
            rate_limit_window_seconds=15,
            retry_seconds=45,
            updated_by="admin",
        )
        await engine.reconcile_once()
        assert engine.policy.auto_block_enabled is False
        assert engine.policy.auto_block_threshold == 5
        assert engine.policy.auto_block_window_seconds == 30
        assert engine.policy.auto_block_seconds == 300
        assert engine.policy.rate_limit_count == 25
        assert engine.policy.rate_limit_window_seconds == 15
        assert engine.max_connections_per_ip == 12
        assert engine.retry_seconds == 45
        assert engine.listeners[binding_id].max_connections_per_ip == 12

        policy_settings.reset_auto_block_settings(db)
        await engine.reconcile_once()
        assert engine.policy.auto_block_enabled is True
        assert engine.policy.auto_block_threshold == 10
        assert engine.policy.auto_block_window_seconds == 60
        assert engine.policy.auto_block_seconds == 900
        assert engine.policy.rate_limit_count == 40
        assert engine.policy.rate_limit_window_seconds == 10
        assert engine.max_connections_per_ip == 20
        assert engine.retry_seconds == 30
        assert engine.listeners[binding_id].max_connections_per_ip == 20

        await engine.shutdown()

    asyncio.run(scenario())

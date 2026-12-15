"""Relay TCP: datos en ambos sentidos y backend caído."""

from __future__ import annotations

import asyncio
import socket

from bind_manager.bindings.models import Binding
from bind_manager.policy.evaluator import AccessPolicy
from bind_manager.policy.models import IpRule
from bind_manager.proxy.relay import BindingListener


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_relay_transmite_en_ambos_sentidos():
    async def scenario():
        async def echo(reader, writer):
            while True:
                data = await reader.read(1024)
                if not data:
                    break
                writer.write(data)
                await writer.drain()
            writer.close()

        echo_server = await asyncio.start_server(echo, "127.0.0.1", 0)
        echo_port = int(echo_server.sockets[0].getsockname()[1])
        binding = Binding(
            binding_id="relay-1",
            name="echo",
            local_host="127.0.0.1",
            local_port=echo_port,
            public_host="127.0.0.1",
            public_port=0,
        )
        listener = BindingListener(binding, connect_timeout=2)
        await listener.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            writer.write(b"hola")
            await writer.drain()
            assert await asyncio.wait_for(reader.readexactly(4), timeout=2) == b"hola"
            writer.close()
            await writer.wait_closed()
            await asyncio.sleep(0.05)
        finally:
            await listener.stop()
            echo_server.close()
            await echo_server.wait_closed()

        assert listener.bytes_client_to_backend >= 4
        assert listener.bytes_backend_to_client >= 4

    asyncio.run(scenario())


def test_relay_bloquea_ip_por_regla():
    async def scenario():
        accepted = []

        async def echo(reader, writer):
            accepted.append(1)
            writer.close()

        echo_server = await asyncio.start_server(echo, "127.0.0.1", 0)
        echo_port = int(echo_server.sockets[0].getsockname()[1])
        binding = Binding(
            binding_id="relay-3",
            name="protegido",
            local_host="127.0.0.1",
            local_port=echo_port,
            public_host="127.0.0.1",
            public_port=0,
        )
        policy = AccessPolicy(auto_block_enabled=False)
        policy.replace(
            [
                IpRule(
                    rule_id="deny-1",
                    scope="global",
                    binding_name="",
                    kind="deny",
                    cidr="127.0.0.1/32",
                    source="manual",
                    enabled=True,
                    expires_at=None,
                )
            ]
        )
        listener = BindingListener(binding, policy=policy)
        await listener.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            assert await asyncio.wait_for(reader.read(), timeout=2) == b""
            writer.close()
            await asyncio.sleep(0.05)
        finally:
            await listener.stop()
            echo_server.close()
            await echo_server.wait_closed()

        assert accepted == []
        assert listener.blocked == 1
        assert policy.take_hits() == {"deny-1": 1}

    asyncio.run(scenario())


def test_relay_backend_caido_registra_error():
    async def scenario():
        binding = Binding(
            binding_id="relay-2",
            name="sin-backend",
            local_host="127.0.0.1",
            local_port=_free_port(),
            public_host="127.0.0.1",
            public_port=0,
        )
        listener = BindingListener(binding, connect_timeout=0.5)
        await listener.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            data = await asyncio.wait_for(reader.read(), timeout=2)
            assert data == b""
            assert listener.last_error is not None
            assert "backend" in listener.last_error
            writer.close()
        finally:
            await listener.stop()

    asyncio.run(scenario())


def test_relay_limita_conexiones_simultaneas_por_ip():
    async def scenario():
        async def echo(reader, writer):
            while True:
                data = await reader.read(1024)
                if not data:
                    break
                writer.write(data)
                await writer.drain()
            writer.close()

        echo_server = await asyncio.start_server(echo, "127.0.0.1", 0)
        echo_port = int(echo_server.sockets[0].getsockname()[1])
        binding = Binding(
            binding_id="relay-limit",
            name="limitado",
            local_host="127.0.0.1",
            local_port=echo_port,
            public_host="127.0.0.1",
            public_port=0,
        )
        listener = BindingListener(binding, max_connections=10, max_connections_per_ip=2)
        await listener.start()
        try:
            r1, w1 = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            w1.write(b"a")
            await w1.drain()
            assert await asyncio.wait_for(r1.readexactly(1), timeout=2) == b"a"

            r2, w2 = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            w2.write(b"b")
            await w2.drain()
            assert await asyncio.wait_for(r2.readexactly(1), timeout=2) == b"b"

            r3, w3 = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            assert await asyncio.wait_for(r3.read(), timeout=2) == b""
            w3.close()

            w1.close()
            await w1.wait_closed()
            await asyncio.sleep(0.05)

            r4, w4 = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            w4.write(b"c")
            await w4.drain()
            assert await asyncio.wait_for(r4.readexactly(1), timeout=2) == b"c"
            w2.close()
            w4.close()
        finally:
            await listener.stop()
            echo_server.close()
            await echo_server.wait_closed()

    asyncio.run(scenario())


def test_relay_aplica_rate_limit_por_ip():
    async def scenario():
        async def echo(reader, writer):
            data = await reader.read(16)
            if data:
                writer.write(data)
                await writer.drain()
            writer.close()

        echo_server = await asyncio.start_server(echo, "127.0.0.1", 0)
        echo_port = int(echo_server.sockets[0].getsockname()[1])
        binding = Binding(
            binding_id="relay-rate",
            name="rate",
            local_host="127.0.0.1",
            local_port=echo_port,
            public_host="127.0.0.1",
            public_port=0,
        )
        policy = AccessPolicy(rate_limit_count=2, rate_limit_window_seconds=10)
        listener = BindingListener(binding, policy=policy)
        await listener.start()
        try:
            for payload in (b"1", b"2"):
                r, w = await asyncio.open_connection("127.0.0.1", listener.bound_port)
                w.write(payload)
                await w.drain()
                assert await asyncio.wait_for(r.readexactly(1), timeout=2) == payload
                w.close()
                await w.wait_closed()

            r3, w3 = await asyncio.open_connection("127.0.0.1", listener.bound_port)
            assert await asyncio.wait_for(r3.read(), timeout=2) == b""
            w3.close()
            await asyncio.sleep(0.05)
        finally:
            await listener.stop()
            echo_server.close()
            await echo_server.wait_closed()

        assert listener.blocked == 1

    asyncio.run(scenario())

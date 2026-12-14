"""Relay TCP: datos en ambos sentidos y backend caído."""

from __future__ import annotations

import asyncio
import socket

from bind_manager.bindings.models import Binding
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

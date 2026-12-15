"""Relay TCP de un binding. Sin MongoDB ni Flask."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import defaultdict

from bind_manager.bindings.models import Binding
from bind_manager.net.cidr import parse_ip
from bind_manager.policy.evaluator import AccessPolicy

BUFFER_SIZE = 65536


class BindingListener:
    """Escucha en el extremo público y reenvía al servicio local."""

    def __init__(
        self,
        binding: Binding,
        *,
        connect_timeout: float = 5.0,
        max_connections: int = 100,
        max_connections_per_ip: int = 0,
        policy: AccessPolicy | None = None,
    ) -> None:
        self.binding = binding
        self.connect_timeout = connect_timeout
        self.max_connections = max_connections
        self.max_connections_per_ip = max_connections_per_ip
        self.policy = policy or AccessPolicy(auto_block_enabled=False)
        self.connections = 0
        self.blocked = 0
        self.bytes_client_to_backend = 0
        self.bytes_backend_to_client = 0
        self.last_error: str | None = None
        self._server: asyncio.AbstractServer | None = None
        self._tasks: set[asyncio.Task] = set()
        self._writers: set[asyncio.StreamWriter] = set()
        self._connections_by_ip: dict[str, int] = defaultdict(int)
        self._log = logging.getLogger("bind_manager.proxy")

    @property
    def listening(self) -> bool:
        return self._server is not None and self._server.is_serving()

    @property
    def bound_port(self) -> int | None:
        if self._server is None or not self._server.sockets:
            return None
        return int(self._server.sockets[0].getsockname()[1])

    async def start(self) -> None:
        """WHEN el puerto no se puede abrir THEN propaga OSError."""
        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.binding.public_host,
            port=self.binding.public_port,
        )
        self.last_error = None
        self._log.info(
            "proxy.listener abierto binding=%s public=%s:%s local=%s:%s",
            self.binding.name,
            self.binding.public_host,
            self.bound_port,
            self.binding.local_host,
            self.binding.local_port,
        )

    async def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.close()
            with contextlib.suppress(Exception):
                await server.wait_closed()
        for writer in list(self._writers):
            with contextlib.suppress(Exception):
                writer.close()
        current = asyncio.current_task()
        tasks = [task for task in self._tasks if task is not current]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self._writers.clear()
        self._connections_by_ip.clear()
        self.connections = 0

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        ip = peer[0] if isinstance(peer, (tuple, list)) and peer else None
        parsed_ip = parse_ip(ip)
        canonical_ip = str(parsed_ip) if parsed_ip is not None else None

        decision = self.policy.evaluate(ip, self.binding.name)
        if not decision.allowed:
            self.blocked += 1
            self._log.info(
                "proxy.bloquear binding=%s ip=%s motivo=%s",
                self.binding.name,
                ip,
                decision.reason,
            )
            await self._close_async(writer)
            return

        if not self.policy.check_rate_limit(ip, self.binding.name):
            self.blocked += 1
            self._log.info(
                "proxy.bloquear binding=%s ip=%s motivo=rate_limit",
                self.binding.name,
                canonical_ip or ip,
            )
            await self._close_async(writer)
            return

        if self.connections >= self.max_connections:
            self.last_error = f"límite de conexiones alcanzado ({self.max_connections})"
            await self._close_async(writer)
            return

        if (
            self.max_connections_per_ip > 0
            and canonical_ip
            and not self.policy.is_allowed(ip, self.binding.name)
            and self._connections_by_ip[canonical_ip] >= self.max_connections_per_ip
        ):
            self._log.info(
                "proxy.limitar binding=%s ip=%s motivo=max_connections_per_ip limite=%s",
                self.binding.name,
                canonical_ip,
                self.max_connections_per_ip,
            )
            await self._close_async(writer)
            return

        self.connections += 1
        if canonical_ip:
            self._connections_by_ip[canonical_ip] += 1
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            backend_reader, backend_writer = await asyncio.wait_for(
                asyncio.open_connection(self.binding.local_host, self.binding.local_port),
                timeout=self.connect_timeout,
            )
        except (OSError, asyncio.TimeoutError) as exc:
            self.last_error = (
                f"backend {self.binding.local_host}:{self.binding.local_port}: {type(exc).__name__}"
            )
            if self.policy.register_failure(ip, self.binding.name):
                self._log.warning(
                    "proxy.autobloqueo ip=%s binding=%s motivo=fallos_consecutivos",
                    ip,
                    self.binding.name,
                )
            await self._close_async(writer)
            self._release_connection(canonical_ip, task)
            return

        self.last_error = None
        self._writers.update({writer, backend_writer})
        try:
            await asyncio.gather(
                self._pump(reader, backend_writer, upload=True),
                self._pump(backend_reader, writer, upload=False),
            )
        finally:
            self._writers.discard(writer)
            self._writers.discard(backend_writer)
            await self._close_async(writer)
            await self._close_async(backend_writer)
            self._release_connection(canonical_ip, task)

    def _release_connection(self, canonical_ip: str | None, task: asyncio.Task | None) -> None:
        self.connections = max(0, self.connections - 1)
        if canonical_ip:
            remaining = self._connections_by_ip.get(canonical_ip, 0) - 1
            if remaining <= 0:
                self._connections_by_ip.pop(canonical_ip, None)
            else:
                self._connections_by_ip[canonical_ip] = remaining
        if task is not None:
            self._tasks.discard(task)

    async def _pump(self, source, destination, *, upload: bool) -> None:
        try:
            while True:
                data = await source.read(BUFFER_SIZE)
                if not data:
                    break
                destination.write(data)
                await destination.drain()
                if upload:
                    self.bytes_client_to_backend += len(data)
                else:
                    self.bytes_backend_to_client += len(data)
        except (ConnectionError, OSError, asyncio.CancelledError):
            pass
        finally:
            with contextlib.suppress(Exception):
                destination.write_eof()

    @staticmethod
    def _close(writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(Exception):
            writer.close()

    @staticmethod
    async def _close_async(writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(Exception):
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=0.5)

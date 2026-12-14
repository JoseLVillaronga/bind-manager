"""Motor de proxy: reconcilia bindings de MongoDB y mantiene los listeners."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
from datetime import datetime, timedelta

from bind_manager.bindings import repository
from bind_manager.bindings.models import Binding, BindingError
from bind_manager.proxy.relay import BindingListener
from bind_manager.shared.clock import utcnow


class ProxyEngine:
    def __init__(
        self,
        db,
        *,
        poll_seconds: int = 2,
        connect_timeout: int = 5,
        max_connections: int = 100,
        retry_seconds: int = 30,
    ) -> None:
        self._db = db
        self.poll_seconds = poll_seconds
        self.connect_timeout = connect_timeout
        self.max_connections = max_connections
        self.retry_seconds = retry_seconds
        self._listeners: dict[str, BindingListener] = {}
        self._retry_at: dict[str, datetime] = {}
        self._stop = asyncio.Event()
        self._started_at = utcnow()
        self._log = logging.getLogger("bind_manager.proxy")

    @property
    def listeners(self) -> dict[str, BindingListener]:
        return self._listeners

    def request_stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(signum, self.request_stop)

        self._log.info("proxy.inicio pid=%s poll=%ss", os.getpid(), self.poll_seconds)
        try:
            while not self._stop.is_set():
                try:
                    await self.reconcile_once()
                except Exception:
                    self._log.exception("proxy.reconcile fallo; reintento en %ss", self.poll_seconds)
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), timeout=self.poll_seconds)
        finally:
            await self.shutdown()

    async def reconcile_once(self) -> None:
        documents = repository.list_bindings(self._db)
        desired: dict[str, Binding] = {}
        for document in documents:
            if not document.get("enabled", True):
                continue
            try:
                binding = Binding.from_document(document)
            except BindingError as exc:
                self._log.warning("proxy.binding invalido id=%s motivo=%s", document.get("_id"), exc)
                continue
            desired[binding.binding_id] = binding

        self._retry_at = {key: value for key, value in self._retry_at.items() if key in desired}

        for binding_id in list(self._listeners):
            listener = self._listeners[binding_id]
            if binding_id not in desired or desired[binding_id] != listener.binding:
                await self._stop_listener(binding_id)

        now = utcnow()
        for binding_id, binding in desired.items():
            if binding_id in self._listeners:
                continue
            retry_at = self._retry_at.get(binding_id)
            if retry_at is not None and retry_at > now:
                continue

            listener = BindingListener(
                binding,
                connect_timeout=self.connect_timeout,
                max_connections=self.max_connections,
            )
            try:
                await listener.start()
            except OSError as exc:
                message = f"{type(exc).__name__}: {exc}"
                self._retry_at[binding_id] = now + timedelta(seconds=self.retry_seconds)
                self._log.error(
                    "proxy.bind fallo binding=%s public=%s:%s motivo=%s",
                    binding.name,
                    binding.public_host,
                    binding.public_port,
                    message,
                )
                repository.save_binding_state(
                    self._db,
                    {
                        "_id": binding_id,
                        "name": binding.name,
                        "listening": False,
                        "error": message,
                        "connections": 0,
                        "bytes_in": 0,
                        "bytes_out": 0,
                        "updated_at": utcnow(),
                    },
                )
                continue

            self._retry_at.pop(binding_id, None)
            self._listeners[binding_id] = listener
            self._log.info(
                "proxy.bind activo binding=%s public=%s:%s local=%s:%s",
                binding.name,
                binding.public_host,
                binding.public_port,
                binding.local_host,
                binding.local_port,
            )

        repository.clear_states_except(self._db, set(desired))
        for listener in self._listeners.values():
            self._save_listener_state(listener)
        repository.save_engine_state(
            self._db,
            {
                "pid": os.getpid(),
                "started_at": self._started_at,
                "last_seen": utcnow(),
                "listening": len(self._listeners),
                "total": len(desired),
            },
        )

    async def _stop_listener(self, binding_id: str) -> None:
        listener = self._listeners.pop(binding_id, None)
        if listener is None:
            return
        await listener.stop()
        repository.clear_binding_state(self._db, binding_id)
        self._log.info("proxy.bind detenido binding=%s", listener.binding.name)

    def _save_listener_state(self, listener: BindingListener) -> None:
        repository.save_binding_state(
            self._db,
            {
                "_id": listener.binding.binding_id,
                "name": listener.binding.name,
                "listening": listener.listening,
                "error": listener.last_error,
                "connections": listener.connections,
                "bytes_in": listener.bytes_client_to_backend,
                "bytes_out": listener.bytes_backend_to_client,
                "updated_at": utcnow(),
            },
        )

    async def shutdown(self) -> None:
        for binding_id in list(self._listeners):
            await self._stop_listener(binding_id)
        try:
            repository.clear_all_binding_states(self._db)
            repository.save_engine_state(
                self._db,
                {
                    "pid": os.getpid(),
                    "started_at": self._started_at,
                    "last_seen": utcnow(),
                    "listening": 0,
                    "total": 0,
                    "stopped": True,
                },
            )
        except Exception:
            self._log.warning("proxy.estado no se pudo limpiar al detener", exc_info=True)
        self._log.info("proxy.detencion completa")

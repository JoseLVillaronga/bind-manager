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
from bind_manager.policy import repository as policy_repository
from bind_manager.policy import settings as policy_settings
from bind_manager.policy.evaluator import AccessPolicy, PendingBlock
from bind_manager.policy.models import IpRule
from bind_manager.proxy.relay import BindingListener
from bind_manager.shared.clock import utcnow
from bind_manager.storage import ensure_indexes


class ProxyEngine:
    def __init__(
        self,
        db,
        *,
        poll_seconds: int = 2,
        connect_timeout: int = 5,
        max_connections: int = 100,
        max_connections_per_ip: int = 20,
        rate_limit_count: int = 40,
        rate_limit_window_seconds: int = 10,
        retry_seconds: int = 30,
        auto_block_enabled: bool = False,
        auto_block_threshold: int = 10,
        auto_block_window_seconds: int = 60,
        auto_block_seconds: int = 900,
        policy: AccessPolicy | None = None,
    ) -> None:
        self._db = db
        self.poll_seconds = poll_seconds
        self.connect_timeout = connect_timeout
        self.max_connections = max_connections
        self.max_connections_per_ip = max_connections_per_ip
        self.retry_seconds = retry_seconds
        self._auto_block_defaults = policy_settings.AutoBlockSettings(
            enabled=auto_block_enabled,
            threshold=auto_block_threshold,
            window_seconds=auto_block_window_seconds,
            block_seconds=auto_block_seconds,
            max_connections_per_ip=max_connections_per_ip,
            rate_limit_count=rate_limit_count,
            rate_limit_window_seconds=rate_limit_window_seconds,
            retry_seconds=retry_seconds,
            source="env",
        )
        self._policy = policy or AccessPolicy(
            auto_block_enabled=auto_block_enabled,
            auto_block_threshold=auto_block_threshold,
            auto_block_window_seconds=auto_block_window_seconds,
            auto_block_seconds=auto_block_seconds,
            rate_limit_count=rate_limit_count,
            rate_limit_window_seconds=rate_limit_window_seconds,
        )
        self._listeners: dict[str, BindingListener] = {}
        self._retry_at: dict[str, datetime] = {}
        self._stop = asyncio.Event()
        self._started_at = utcnow()
        self._indexes_ensured = False
        self._log = logging.getLogger("bind_manager.proxy")

    @property
    def policy(self) -> AccessPolicy:
        return self._policy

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
        blocks = self._policy.peek_auto_blocks()
        hits = self._policy.take_hits()
        try:
            rules, documents, auto_block = await asyncio.to_thread(
                self._sync_flush_and_fetch, blocks, hits
            )
        except Exception:
            self._policy.restore_hits(hits)
            raise
        if blocks:
            self._policy.clear_auto_blocks(len(blocks))
        self._policy.configure_auto_block(
            enabled=auto_block.enabled,
            threshold=auto_block.threshold,
            window_seconds=auto_block.window_seconds,
            block_seconds=auto_block.block_seconds,
        )
        self._policy.configure_rate_limit(
            count=auto_block.rate_limit_count,
            window_seconds=auto_block.rate_limit_window_seconds,
        )
        self.max_connections_per_ip = auto_block.max_connections_per_ip
        self.retry_seconds = auto_block.retry_seconds
        for listener in self._listeners.values():
            listener.max_connections_per_ip = self.max_connections_per_ip
        self._policy.replace(rules)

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
        bind_errors: list[dict] = []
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
                max_connections_per_ip=self.max_connections_per_ip,
                policy=self._policy,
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
                bind_errors.append(
                    {
                        "_id": binding_id,
                        "name": binding.name,
                        "listening": False,
                        "error": message,
                        "connections": 0,
                        "bytes_in": 0,
                        "bytes_out": 0,
                        "updated_at": utcnow(),
                    }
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

        listener_states = [self._listener_state_doc(listener) for listener in self._listeners.values()]
        engine_state = {
            "pid": os.getpid(),
            "started_at": self._started_at,
            "last_seen": utcnow(),
            "listening": len(self._listeners),
            "total": len(desired),
            "stopped": False,
        }
        await asyncio.to_thread(
            self._sync_persist_states,
            set(desired),
            bind_errors,
            listener_states,
            engine_state,
        )

    async def _stop_listener(self, binding_id: str) -> None:
        listener = self._listeners.pop(binding_id, None)
        if listener is None:
            return
        await listener.stop()
        await asyncio.to_thread(repository.clear_binding_state, self._db, binding_id)
        self._log.info("proxy.bind detenido binding=%s", listener.binding.name)

    @staticmethod
    def _listener_state_doc(listener: BindingListener) -> dict:
        return {
            "_id": listener.binding.binding_id,
            "name": listener.binding.name,
            "listening": listener.listening,
            "error": listener.last_error,
            "connections": listener.connections,
            "blocked": listener.blocked,
            "bytes_in": listener.bytes_client_to_backend,
            "bytes_out": listener.bytes_backend_to_client,
            "updated_at": utcnow(),
        }

    def _sync_write_policy(self, blocks: list[PendingBlock], hits: dict[str, int]) -> None:
        for block in blocks:
            policy_repository.upsert_auto_rule(
                self._db,
                ip=block.ip,
                reason=block.reason,
                expires_at=block.until,
            )
            self._log.warning(
                "proxy.autobloqueo ip=%s hasta=%s motivo=%s",
                block.ip,
                block.until.isoformat(timespec="seconds"),
                block.reason,
            )
        if hits:
            policy_repository.increment_hits(self._db, hits)

    def _sync_flush_and_fetch(
        self, blocks: list[PendingBlock], hits: dict[str, int]
    ) -> tuple[list[IpRule], list[dict], policy_settings.AutoBlockSettings]:
        if not self._indexes_ensured:
            ensure_indexes(self._db)
            self._indexes_ensured = True
        self._sync_write_policy(blocks, hits)
        rules = [IpRule.from_document(document) for document in policy_repository.list_rules(self._db)]
        documents = repository.list_bindings(self._db)
        auto_block = policy_settings.resolve_auto_block_settings(
            self._db, self._auto_block_defaults
        )
        return rules, documents, auto_block

    def _sync_persist_states(
        self,
        keep_ids: set[str],
        bind_errors: list[dict],
        listener_states: list[dict],
        engine_state: dict,
    ) -> None:
        repository.clear_states_except(self._db, keep_ids)
        for state in bind_errors:
            repository.save_binding_state(self._db, state)
        for state in listener_states:
            repository.save_binding_state(self._db, state)
        repository.save_engine_state(self._db, engine_state)

    def _sync_shutdown_state(self, engine_state: dict) -> None:
        repository.clear_all_binding_states(self._db)
        repository.save_engine_state(self._db, engine_state)

    async def shutdown(self) -> None:
        for binding_id in list(self._listeners):
            await self._stop_listener(binding_id)
        blocks = self._policy.peek_auto_blocks()
        hits = self._policy.take_hits()
        try:
            await asyncio.to_thread(self._sync_write_policy, blocks, hits)
            if blocks:
                self._policy.clear_auto_blocks(len(blocks))
        except Exception:
            self._policy.restore_hits(hits)
            self._log.warning("policy.flush fallo al detener", exc_info=True)
        try:
            await asyncio.to_thread(
                self._sync_shutdown_state,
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

"""Evaluación de reglas y detección de auto-bloqueo."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta

from bind_manager.net.cidr import parse_ip
from bind_manager.policy.models import IpRule, host_network
from bind_manager.shared.clock import utcnow


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    rule_id: str | None = None


@dataclass(frozen=True)
class PendingBlock:
    ip: str
    until: datetime
    reason: str


class AccessPolicy:
    """Precedencia: allow manual > deny manual > deny auto > permitir."""

    def __init__(
        self,
        *,
        auto_block_enabled: bool = False,
        auto_block_threshold: int = 10,
        auto_block_window_seconds: int = 60,
        auto_block_seconds: int = 900,
        rate_limit_count: int = 0,
        rate_limit_window_seconds: int = 10,
    ) -> None:
        self.auto_block_enabled = auto_block_enabled
        self.auto_block_threshold = auto_block_threshold
        self.auto_block_window_seconds = auto_block_window_seconds
        self.auto_block_seconds = auto_block_seconds
        self.rate_limit_count = rate_limit_count
        self.rate_limit_window_seconds = rate_limit_window_seconds
        self._allow: list[IpRule] = []
        self._deny_manual: list[IpRule] = []
        self._deny_auto: list[IpRule] = []
        self._hits: dict[str, int] = defaultdict(int)
        self._failures: dict[str, deque] = defaultdict(deque)
        self._rate_hits: dict[str, deque] = defaultdict(deque)
        self._pending_blocks: list[PendingBlock] = []

    def configure_auto_block(
        self,
        *,
        enabled: bool,
        threshold: int,
        window_seconds: int,
        block_seconds: int,
    ) -> None:
        self.auto_block_enabled = enabled
        self.auto_block_threshold = threshold
        self.auto_block_window_seconds = window_seconds
        self.auto_block_seconds = block_seconds
        if not enabled:
            self._failures.clear()

    def configure_rate_limit(self, *, count: int, window_seconds: int) -> None:
        self.rate_limit_count = count
        self.rate_limit_window_seconds = window_seconds
        if count <= 0:
            self._rate_hits.clear()

    def replace(self, rules: list[IpRule]) -> None:
        now = utcnow()
        self._prune_failures(now)
        self._prune_rate_hits(now)
        allow, deny_manual, deny_auto = [], [], []
        for rule in rules:
            if not rule.is_active(now):
                continue
            if rule.kind == "allow":
                allow.append(rule)
            elif rule.source == "auto":
                deny_auto.append(rule)
            else:
                deny_manual.append(rule)
        self._allow = allow
        self._deny_manual = deny_manual
        self._deny_auto = deny_auto

    def evaluate(self, ip: str | None, binding_name: str) -> Decision:
        address = parse_ip(ip)
        if address is None:
            return Decision(False, "ip_ilegible")
        now = utcnow()
        for rule in self._allow:
            if rule.is_active(now) and rule.matches(address, binding_name):
                return Decision(True, f"allow:{rule.cidr}", rule.rule_id)
        for rule in self._deny_manual:
            if rule.is_active(now) and rule.matches(address, binding_name):
                self._record_hit(rule)
                return Decision(False, f"deny_manual:{rule.cidr}", rule.rule_id)
        for rule in self._deny_auto:
            if rule.is_active(now) and rule.matches(address, binding_name):
                self._record_hit(rule)
                return Decision(False, f"deny_auto:{rule.cidr}", rule.rule_id)
        return Decision(True, "default")

    def is_allowed(self, ip: str | None, binding_name: str = "") -> bool:
        """True si la IP coincide con una regla `allow` manual activa."""
        address = parse_ip(ip)
        if address is None:
            return False
        return self._is_allowed(address, binding_name, utcnow())

    def check_rate_limit(self, ip: str | None, binding_name: str = "") -> bool:
        """WHEN la IP excede rate_limit_count en la ventana THEN devuelve False y suma fallo."""
        if self.rate_limit_count <= 0:
            return True
        address = parse_ip(ip)
        if address is None:
            return False
        now = utcnow()
        if self._is_allowed(address, binding_name, now):
            return True
        canonical_ip = str(address)
        cutoff = now - timedelta(seconds=self.rate_limit_window_seconds)
        window = deque(ts for ts in self._rate_hits[canonical_ip] if ts > cutoff)
        if len(window) >= self.rate_limit_count:
            self._rate_hits[canonical_ip] = window
            self.register_failure(canonical_ip, binding_name)
            return False
        window.append(now)
        self._rate_hits[canonical_ip] = window
        return True

    def register_failure(self, ip: str | None, binding_name: str = "") -> bool:
        """WHEN se alcanza el umbral THEN bloquea en memoria y encola la regla."""
        if not self.auto_block_enabled or not ip:
            return False
        address = parse_ip(ip)
        if address is None:
            return False
        canonical_ip = str(address)
        now = utcnow()
        if self._is_allowed(address, binding_name, now) or self._is_blocked(canonical_ip):
            self._failures.pop(canonical_ip, None)
            return False

        cutoff = now - timedelta(seconds=self.auto_block_window_seconds)
        window = deque(ts for ts in self._failures[canonical_ip] if ts > cutoff)
        window.append(now)
        self._failures[canonical_ip] = window
        if len(window) < self.auto_block_threshold:
            return False

        self._failures.pop(canonical_ip, None)
        until = now + timedelta(seconds=self.auto_block_seconds)
        reason = f"{self.auto_block_threshold} fallos en {self.auto_block_window_seconds}s"
        self._pending_blocks.append(PendingBlock(ip=canonical_ip, until=until, reason=reason))
        self._deny_auto.append(
            IpRule(
                rule_id=None,
                scope="global",
                binding_name="",
                kind="deny",
                cidr=host_network(canonical_ip),
                source="auto",
                enabled=True,
                expires_at=until,
                reason=reason,
            )
        )
        return True

    def take_hits(self) -> dict[str, int]:
        hits = dict(self._hits)
        self._hits.clear()
        return hits

    def restore_hits(self, deltas: dict[str, int]) -> None:
        for rule_id, delta in deltas.items():
            if rule_id and delta > 0:
                self._hits[rule_id] += delta

    def peek_auto_blocks(self) -> list[PendingBlock]:
        return list(self._pending_blocks)

    def clear_auto_blocks(self, count: int | None = None) -> None:
        if count is None:
            self._pending_blocks.clear()
        elif count > 0:
            del self._pending_blocks[:count]

    def _record_hit(self, rule: IpRule) -> None:
        if rule.rule_id:
            self._hits[rule.rule_id] += 1

    def _is_allowed(self, address, binding_name: str, now: datetime) -> bool:
        for rule in self._allow:
            if rule.is_active(now) and rule.matches(address, binding_name):
                return True
        return False

    def _prune_failures(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self.auto_block_window_seconds)
        stale = [
            ip
            for ip, timestamps in self._failures.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for ip in stale:
            self._failures.pop(ip, None)

    def _prune_rate_hits(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self.rate_limit_window_seconds)
        stale = [
            ip
            for ip, timestamps in self._rate_hits.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for ip in stale:
            self._rate_hits.pop(ip, None)

    def _is_blocked(self, ip: str) -> bool:
        address = parse_ip(ip)
        if address is None:
            return False
        now = utcnow()
        for rule in self._deny_auto:
            if rule.is_active(now) and rule.matches(address, ""):
                return True
        return False

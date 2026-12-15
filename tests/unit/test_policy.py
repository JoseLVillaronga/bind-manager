"""Evaluación de reglas y auto-bloqueo en memoria."""

from __future__ import annotations

from datetime import timedelta

from bind_manager.policy.evaluator import AccessPolicy
from bind_manager.policy.models import IpRule
from bind_manager.shared.clock import utcnow


def build_policy(*rules: IpRule, enabled: bool = False, threshold: int = 3) -> AccessPolicy:
    policy = AccessPolicy(
        auto_block_enabled=enabled,
        auto_block_threshold=threshold,
        auto_block_window_seconds=60,
        auto_block_seconds=900,
    )
    policy.replace(list(rules))
    return policy


def rule(
    *,
    rule_id: str = "r1",
    scope: str = "global",
    binding_name: str = "",
    kind: str = "deny",
    cidr: str = "192.168.1.0/24",
    source: str = "manual",
    enabled: bool = True,
    expires_at=None,
) -> IpRule:
    return IpRule(
        rule_id=rule_id,
        scope=scope,
        binding_name=binding_name,
        kind=kind,
        cidr=cidr,
        source=source,
        enabled=enabled,
        expires_at=expires_at,
    )


def test_sin_reglas_todo_permitido():
    assert build_policy().evaluate("192.168.1.10", "web").allowed is True


def test_deny_global_manual():
    decision = build_policy(rule()).evaluate("192.168.1.10", "web")
    assert decision.allowed is False
    assert "deny_manual" in decision.reason


def test_deny_por_binding_solo_afecta_a_ese_binding():
    policy = build_policy(rule(scope="binding", binding_name="web"))
    assert policy.evaluate("192.168.1.10", "web").allowed is False
    assert policy.evaluate("192.168.1.10", "otro").allowed is True


def test_allow_manual_gana_sobre_deny():
    policy = build_policy(
        rule(rule_id="allow", kind="allow", cidr="192.168.1.10/32"),
        rule(rule_id="deny", kind="deny", cidr="192.168.1.0/24"),
    )
    assert policy.evaluate("192.168.1.10", "web").allowed is True
    assert policy.evaluate("192.168.1.20", "web").allowed is False


def test_allow_gana_sobre_auto():
    policy = build_policy(
        rule(rule_id="allow", kind="allow", cidr="192.168.1.10/32"),
        rule(rule_id="auto", source="auto", cidr="0.0.0.0/0"),
    )
    assert policy.evaluate("192.168.1.10", "web").allowed is True


def test_auto_deny_bloquea_y_caduca():
    active = build_policy(rule(source="auto", cidr="10.0.0.0/8"))
    assert active.evaluate("10.1.2.3", "web").allowed is False

    expired = build_policy(
        rule(source="auto", cidr="10.0.0.0/8", expires_at=utcnow() - timedelta(seconds=1))
    )
    assert expired.evaluate("10.1.2.3", "web").allowed is True


def test_regla_deshabilitada_se_ignora():
    assert build_policy(rule(enabled=False)).evaluate("192.168.1.10", "web").allowed is True


def test_ip_ilegible_deniega():
    decision = build_policy().evaluate("basura", "web")
    assert decision.allowed is False
    assert decision.reason == "ip_ilegible"


def test_hits_se_acumulan_y_se_consumen():
    policy = build_policy(rule(rule_id="r1"))
    policy.evaluate("192.168.1.10", "web")
    policy.evaluate("192.168.1.11", "web")
    assert policy.take_hits() == {"r1": 2}
    assert policy.take_hits() == {}


def test_auto_bloqueo_por_umbral():
    policy = build_policy(enabled=True, threshold=3)
    assert policy.register_failure("203.0.113.9") is False
    assert policy.register_failure("203.0.113.9") is False
    assert policy.register_failure("203.0.113.9") is True

    assert policy.evaluate("203.0.113.9", "web").allowed is False
    blocks = policy.peek_auto_blocks()
    assert len(blocks) == 1
    assert blocks[0].ip == "203.0.113.9"

    assert policy.register_failure("203.0.113.9") is False
    assert len(policy.peek_auto_blocks()) == 1


def test_auto_bloqueo_deshabilitado():
    policy = build_policy(enabled=False, threshold=1)
    assert policy.register_failure("203.0.113.9") is False
    assert policy.peek_auto_blocks() == []


def test_deny_ipv4_bloquea_ipv4_mapped_ipv6():
    policy = build_policy(rule(cidr="203.0.113.0/24"))
    decision = policy.evaluate("::ffff:203.0.113.9", "web")
    assert decision.allowed is False
    assert "deny_manual" in decision.reason


def test_regla_con_cidr_corrupto_no_rompe_evaluacion():
    policy = build_policy(rule(cidr="no-es-cidr"))
    assert policy.evaluate("203.0.113.9", "web").allowed is True


def test_allow_manual_evita_autobloqueo():
    policy = build_policy(
        rule(rule_id="a1", scope="binding", binding_name="web", kind="allow", cidr="203.0.113.9/32"),
        enabled=True,
        threshold=2,
    )
    assert policy.register_failure("203.0.113.9", "web") is False
    assert policy.register_failure("203.0.113.9", "web") is False
    assert policy.peek_auto_blocks() == []
    assert policy.evaluate("203.0.113.9", "web").allowed is True


def test_autobloqueo_normaliza_ipv4_mapped():
    policy = build_policy(enabled=True, threshold=2)
    assert policy.register_failure("::ffff:203.0.113.9", "web") is False
    assert policy.register_failure("203.0.113.9", "web") is True
    blocks = policy.peek_auto_blocks()
    assert len(blocks) == 1
    assert blocks[0].ip == "203.0.113.9"


def test_replace_poda_fallos_expirados():
    policy = build_policy(enabled=True, threshold=5)
    policy.register_failure("203.0.113.9", "web")
    assert "203.0.113.9" in policy._failures
    policy._failures["203.0.113.9"][0] = utcnow() - timedelta(seconds=120)
    policy.replace([])
    assert "203.0.113.9" not in policy._failures


def test_rate_limit_rechaza_exceso_y_dispara_autobloqueo():
    policy = AccessPolicy(
        auto_block_enabled=True,
        auto_block_threshold=2,
        auto_block_window_seconds=60,
        auto_block_seconds=900,
        rate_limit_count=2,
        rate_limit_window_seconds=10,
    )
    assert policy.check_rate_limit("203.0.113.9", "web") is True
    assert policy.check_rate_limit("::ffff:203.0.113.9", "web") is True
    assert policy.check_rate_limit("203.0.113.9", "web") is False
    assert policy.peek_auto_blocks() == []
    assert policy.check_rate_limit("203.0.113.9", "web") is False
    assert len(policy.peek_auto_blocks()) == 1
    assert policy.evaluate("203.0.113.9", "web").allowed is False


def test_rate_limit_respeta_allow_manual():
    policy = AccessPolicy(
        auto_block_enabled=True,
        auto_block_threshold=1,
        rate_limit_count=1,
        rate_limit_window_seconds=10,
    )
    policy.replace([rule(rule_id="a1", kind="allow", cidr="203.0.113.9/32")])
    assert policy.check_rate_limit("203.0.113.9", "web") is True
    assert policy.check_rate_limit("203.0.113.9", "web") is True
    assert policy.peek_auto_blocks() == []


def test_rate_limit_poda_entradas_expiradas():
    policy = AccessPolicy(rate_limit_count=5, rate_limit_window_seconds=10)
    assert policy.check_rate_limit("203.0.113.9", "web") is True
    policy._rate_hits["203.0.113.9"][0] = utcnow() - timedelta(seconds=30)
    policy.replace([])
    assert "203.0.113.9" not in policy._rate_hits

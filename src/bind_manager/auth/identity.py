"""Identidad del administrador.

El usuario admin vive en el entorno (APP_ADMIN_PASS), nunca en MongoDB.
Consecuencia: no se puede borrar por error y su hash no se puede filtrar.
"""

from __future__ import annotations

import hmac

ADMIN_USERNAME = "admin"
ADMIN_ROLE = "admin"
RESERVED_USERNAMES = frozenset({ADMIN_USERNAME})


def verify_admin_password(candidate: str, expected: str) -> bool:
    """Comparación en tiempo constante."""
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))

"""Reloj único del proyecto."""

from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Devuelve UTC sin tzinfo.

    Motivo: PyMongo guarda en UTC y devuelve datetimes naive. Usar siempre naive
    evita TypeError al comparar instantes leídos de MongoDB con instantes actuales.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)

"""Invariantes de los artefactos de despliegue."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
INSTALLER = DEPLOY / "install.sh"
UNIT_TEMPLATE = DEPLOY / "systemd" / "bind-manager-web.service.in"


def test_installer_existe_y_es_seguro():
    text = INSTALLER.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env bash")
    assert "set -Eeuo pipefail" in text
    assert "/home/" not in text
    assert "--force-reinstall" in text


def test_unit_es_plantilla_parametrizada():
    text = UNIT_TEMPLATE.read_text(encoding="utf-8")
    for placeholder in ("@APP_DIR@", "@VENV_DIR@", "@ENV_FILE@", "@SERVICE_USER@", "@SERVICE_GROUP@"):
        assert placeholder in text
    assert "/opt/bind-manager" not in text


def test_unit_endurecimiento_presente():
    text = UNIT_TEMPLATE.read_text(encoding="utf-8")
    for directive in (
        "NoNewPrivileges=true",
        "ProtectSystem=full",
        "ProtectHome=true",
        "PrivateTmp=true",
        "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX",
        "Restart=on-failure",
    ):
        assert directive in text


def test_no_hay_unidad_duplicada_sin_plantilla():
    legacy = DEPLOY / "systemd" / "bind-manager-web.service"
    assert not legacy.exists(), "La unidad debe generarse desde la plantilla .in"


def test_installer_sintaxis_bash():
    if shutil.which("bash") is None:
        pytest.skip("bash no disponible")
    result = subprocess.run(
        ["bash", "-n", str(INSTALLER)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr

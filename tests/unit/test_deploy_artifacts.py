"""Invariantes de los artefactos de despliegue."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
INSTALLER = DEPLOY / "install.sh"
UNIT_TEMPLATE = DEPLOY / "systemd" / "bind-manager-web.service.in"
PROXY_UNIT_TEMPLATE = DEPLOY / "systemd" / "bind-manager-proxy.service.in"
UNIT_TEMPLATES = (UNIT_TEMPLATE, PROXY_UNIT_TEMPLATE)


def test_installer_existe_y_es_seguro():
    text = INSTALLER.read_text(encoding="utf-8")
    assert text.startswith("#!/usr/bin/env bash")
    assert "set -Eeuo pipefail" in text
    assert "/home/" not in text
    assert "--force-reinstall" in text
    assert "rsync -a --delete" in text
    assert "--delete-excluded" not in text


@pytest.mark.parametrize("template", UNIT_TEMPLATES, ids=["web", "proxy"])
def test_unit_es_plantilla_parametrizada(template: Path):
    text = template.read_text(encoding="utf-8")
    for placeholder in ("@APP_DIR@", "@VENV_DIR@", "@ENV_FILE@", "@SERVICE_USER@", "@SERVICE_GROUP@"):
        assert placeholder in text
    assert "/opt/bind-manager" not in text


@pytest.mark.parametrize("template", UNIT_TEMPLATES, ids=["web", "proxy"])
def test_unit_endurecimiento_presente(template: Path):
    text = template.read_text(encoding="utf-8")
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
    for name in ("bind-manager-web.service", "bind-manager-proxy.service"):
        legacy = DEPLOY / "systemd" / name
        assert not legacy.exists(), f"La unidad {name} debe generarse desde su plantilla .in"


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

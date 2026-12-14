#!/usr/bin/env bash
# Instalador systemd de bind-manager (GUI web y motor de proxy TCP).
#
# WHEN se ejecuta como root en un host con systemd
# THEN copia el código, crea venv y usuario de sistema, valida el entorno,
#      instala las unidades y arranca los servicios.
#
# Uso:
#   sudo deploy/install.sh install
#   sudo deploy/install.sh install --no-start
#   sudo deploy/install.sh uninstall [--purge]
#        deploy/install.sh status
#
# Precondiciones: python3 con venv, rsync, systemd y red para pip.
# Seguridad: los valores de .env nunca se imprimen.

set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"

APP_DIR="/opt/bind-manager"
SERVICE_USER="bindmanager"
SERVICE_NAME="bind-manager-web"
ENV_SOURCE="$REPO_DIR/.env"
PYTHON_BIN="${PYTHON_BIN:-python3}"
MODE="install"
START_SERVICE=1
PURGE=0

UNIT_TEMPLATE="$REPO_DIR/deploy/systemd/bind-manager-web.service.in"
UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"

INSTALL_PROXY=1
PROXY_SERVICE_NAME="bind-manager-proxy"
PROXY_UNIT_TEMPLATE="$REPO_DIR/deploy/systemd/bind-manager-proxy.service.in"
PROXY_UNIT_PATH="/etc/systemd/system/${PROXY_SERVICE_NAME}.service"

info() { printf '==> %s\n' "$*"; }
warn() { printf 'AVISO: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Instalador systemd de bind-manager (GUI y motor de proxy)

Uso:
  sudo deploy/install.sh install [opciones]
  sudo deploy/install.sh uninstall [--purge]
       deploy/install.sh status

Opciones de install:
  --app-dir RUTA     Directorio de instalación (por defecto /opt/bind-manager)
  --user NOMBRE      Usuario de sistema (por defecto bindmanager)
  --service NOMBRE   Nombre de la unidad (por defecto bind-manager-web)
  --env-source RUTA  .env de origen (por defecto ./.env del repositorio)
  --no-start         Instala y habilita, sin arrancar los servicios
  --no-proxy         Instala solo la GUI, sin el motor de proxy

Opciones de uninstall:
  --purge            Elimina también APP_DIR y el usuario de sistema

Ejemplos:
  sudo deploy/install.sh install
  sudo deploy/install.sh install --app-dir /srv/bind-manager --no-start
  sudo deploy/install.sh uninstall

EOF
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      install | uninstall | status) MODE="$1" ;;
      --app-dir) APP_DIR="${2:?Falta valor para --app-dir}"; shift ;;
      --user) SERVICE_USER="${2:?Falta valor para --user}"; shift ;;
      --service) SERVICE_NAME="${2:?Falta valor para --service}"; shift ;;
      --env-source) ENV_SOURCE="${2:?Falta valor para --env-source}"; shift ;;
      --no-start) START_SERVICE=0 ;;
      --no-proxy) INSTALL_PROXY=0 ;;
      --purge) PURGE=1 ;;
      -h | --help) usage; exit 0 ;;
      *) die "Opción desconocida: $1 (usa --help)" ;;
    esac
    shift
  done
  if [ "$APP_DIR" != "/" ]; then
    APP_DIR="${APP_DIR%/}"
  fi
  UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
}

require_root() {
  [ "$(id -u)" -eq 0 ] || die "Necesitas root. Ejecuta: sudo $SCRIPT_DIR/install.sh $MODE"
}

validate_inputs() {
  [ -n "$APP_DIR" ] || die "APP_DIR vacío"
  case "$APP_DIR" in
    / | /usr | /usr/local | /etc | /var | /root | /home | /opt) die "APP_DIR inválido: $APP_DIR" ;;
  esac
  case "$APP_DIR" in
    *'|'* | *'&'* | *$'\n'*) die "APP_DIR no puede contener '|', '&' ni saltos de línea" ;;
  esac
  case "$SERVICE_USER$SERVICE_NAME" in
    *'|'* | *'&'* | *'/'* | *$'\n'*) die "SERVICE_USER y SERVICE_NAME contienen caracteres inválidos" ;;
  esac
  case "$APP_DIR/" in
    "$REPO_DIR/"*) die "--app-dir no puede estar dentro del repositorio ($REPO_DIR)" ;;
  esac
  [ -f "$REPO_DIR/pyproject.toml" ] || die "No se encontró pyproject.toml en $REPO_DIR"
  [ -f "$UNIT_TEMPLATE" ] || die "No se encontró la plantilla $UNIT_TEMPLATE"
  if [ "$INSTALL_PROXY" -eq 1 ]; then
    [ -f "$PROXY_UNIT_TEMPLATE" ] || die "No se encontró la plantilla $PROXY_UNIT_TEMPLATE"
  fi
  command -v systemctl >/dev/null || die "systemd no disponible en este host"
  command -v rsync >/dev/null || die "rsync no instalado (apt install rsync)"
  command -v getent >/dev/null || die "getent no disponible"
  "$PYTHON_BIN" -c 'import venv, ensurepip' >/dev/null 2>&1 \
    || die "$PYTHON_BIN no tiene venv/ensurepip (apt install python3-venv)"
  if [ ! -f "$APP_DIR/.env" ] && [ ! -f "$ENV_SOURCE" ]; then
    die "Falta .env. Copia .env.example a .env, edítalo y reintenta."
  fi
}

ensure_service_user() {
  if ! getent group "$SERVICE_USER" >/dev/null; then
    info "Creando grupo de sistema $SERVICE_USER"
    groupadd --system "$SERVICE_USER"
  fi
  if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    info "Creando usuario de sistema $SERVICE_USER"
    useradd --system --gid "$SERVICE_USER" --home-dir "$APP_DIR" \
      --shell /usr/sbin/nologin --no-create-home "$SERVICE_USER"
  fi
}

sync_code() {
  info "Copiando código a $APP_DIR"
  mkdir -p "$APP_DIR"
  rsync -a --delete \
    --exclude 'venv' --exclude '.git' --exclude '.env' \
    --exclude 'build' --exclude 'dist' \
    --exclude '.pytest_cache' --exclude '__pycache__' --exclude '*.egg-info' \
    --exclude 'tests' \
    "$REPO_DIR/" "$APP_DIR/"
}

ensure_venv() {
  if [ ! -x "$APP_DIR/venv/bin/python" ]; then
    info "Creando venv en $APP_DIR/venv"
    "$PYTHON_BIN" -m venv "$APP_DIR/venv"
  fi
  info "Actualizando pip (requiere red)"
  "$APP_DIR/venv/bin/python" -m pip install --quiet --upgrade pip \
    || warn "No se pudo actualizar pip; se continúa con la versión instalada."
  info "Instalando bind-manager y dependencias"
  "$APP_DIR/venv/bin/python" -m pip install --quiet --upgrade "$APP_DIR" \
    || die "pip install falló. Revisa la red o PIP_INDEX_URL y reintenta."
  info "Refrescando el paquete instalado"
  "$APP_DIR/venv/bin/python" -m pip install --quiet --force-reinstall --no-deps "$APP_DIR" \
    || die "No se pudo refrescar el paquete en $APP_DIR/venv."
}

verify_install() {
  local pkg_dir rel
  "$APP_DIR/venv/bin/python" -c 'import bind_manager, flask, gunicorn, pymongo' >/dev/null 2>&1 \
    || die "Dependencias incompletas en $APP_DIR/venv. Revisa la salida de pip."
  pkg_dir="$("$APP_DIR/venv/bin/python" -c 'import os, bind_manager; print(os.path.dirname(bind_manager.__file__))')" \
    || die "No se pudo localizar bind_manager en $APP_DIR/venv."
  for rel in \
    config.py \
    auth/routes.py \
    bindings/routes.py \
    policy/evaluator.py \
    proxy/engine.py \
    templates/auth/login.html \
    templates/ports/_status_fragment.html; do
    if ! cmp -s "$APP_DIR/src/bind_manager/$rel" "$pkg_dir/$rel"; then
      die "El paquete instalado no coincide con $APP_DIR/src ($rel). Ejecuta de nuevo el instalador."
    fi
  done
}

install_env_file() {
  local target="$APP_DIR/.env"
  if [ -f "$target" ]; then
    warn "Se conserva el .env existente en $target (no se sobrescriben secretos)."
  else
    [ -f "$ENV_SOURCE" ] || die "No existe $ENV_SOURCE y $target tampoco."
    install -m 0640 -o root -g "$SERVICE_USER" "$ENV_SOURCE" "$target"
  fi
  chown root:"$SERVICE_USER" "$target"
  chmod 0640 "$target"
}

validate_config() {
  info "Validando configuración de entorno"
  (
    cd "$APP_DIR" || exit 1
    "$APP_DIR/venv/bin/python" - "$APP_DIR/.env" <<'PY'
import sys

from dotenv import load_dotenv

from bind_manager.config import load_config

load_dotenv(sys.argv[1], override=True)
cfg = load_config()
print(f"config OK: bind={cfg.app_bind_host} puerto={cfg.app_port} redes={len(cfg.local_nets)}")
PY
  ) || die "Configuración inválida en $APP_DIR/.env. Corrige el campo indicado arriba."
}

fix_permissions() {
  info "Ajustando permisos de $APP_DIR"
  chown -R root:"$SERVICE_USER" "$APP_DIR"
  chmod -R g+rX,o-rwx "$APP_DIR"
  chmod 0750 "$APP_DIR"
  chmod 0640 "$APP_DIR/.env"
}

render_unit() {
  info "Generando unidad $UNIT_PATH"
  sed \
    -e "s|@APP_DIR@|$APP_DIR|g" \
    -e "s|@VENV_DIR@|$APP_DIR/venv|g" \
    -e "s|@ENV_FILE@|$APP_DIR/.env|g" \
    -e "s|@SERVICE_USER@|$SERVICE_USER|g" \
    -e "s|@SERVICE_GROUP@|$SERVICE_USER|g" \
    "$UNIT_TEMPLATE" >"$UNIT_PATH"
  chmod 0644 "$UNIT_PATH"
  chown root:root "$UNIT_PATH"
  if command -v systemd-analyze >/dev/null; then
    systemd-analyze verify "$UNIT_PATH" >/dev/null 2>&1 \
      || warn "systemd-analyze reportó advertencias en $UNIT_PATH (se continúa)."
  fi
}

render_proxy_unit() {
  info "Generando unidad $PROXY_UNIT_PATH"
  sed \
    -e "s|@APP_DIR@|$APP_DIR|g" \
    -e "s|@VENV_DIR@|$APP_DIR/venv|g" \
    -e "s|@ENV_FILE@|$APP_DIR/.env|g" \
    -e "s|@SERVICE_USER@|$SERVICE_USER|g" \
    -e "s|@SERVICE_GROUP@|$SERVICE_USER|g" \
    "$PROXY_UNIT_TEMPLATE" >"$PROXY_UNIT_PATH"
  chmod 0644 "$PROXY_UNIT_PATH"
  chown root:root "$PROXY_UNIT_PATH"
  if command -v systemd-analyze >/dev/null; then
    systemd-analyze verify "$PROXY_UNIT_PATH" >/dev/null 2>&1 \
      || warn "systemd-analyze reportó advertencias en $PROXY_UNIT_PATH (se continúa)."
  fi
}

health_check() {
  command -v curl >/dev/null || {
    warn "curl no instalado; se omite el healthcheck."
    return 0
  }
  local port host url attempt
  port="$(
    "$APP_DIR/venv/bin/python" - "$APP_DIR/.env" <<'PY'
import os
import sys

from dotenv import load_dotenv

load_dotenv(sys.argv[1], override=True)
print(os.getenv("APP_PORT", "8080"))
PY
  )"
  host="$(
    "$APP_DIR/venv/bin/python" - "$APP_DIR/.env" <<'PY'
import os
import sys

from dotenv import load_dotenv

load_dotenv(sys.argv[1], override=True)
value = os.getenv("APP_BIND_HOST", "0.0.0.0")
print("127.0.0.1" if value in ("0.0.0.0", "::", "") else value)
PY
  )"
  url="http://$host:$port/healthz"
  for attempt in 1 2 3 4 5; do
    if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
      info "Healthcheck OK: $url"
      return 0
    fi
    sleep 1
  done
  warn "Healthcheck falló en $url. Revisa: journalctl -u $SERVICE_NAME -n 50"
  return 0
}

start_service() {
  info "Arrancando $SERVICE_NAME"
  systemctl restart "$SERVICE_NAME"
  local attempt
  for attempt in 1 2 3 4 5; do
    sleep 1
    if systemctl is-active --quiet "$SERVICE_NAME"; then
      health_check
      return 0
    fi
  done
  systemctl --no-pager --full status "$SERVICE_NAME" || true
  journalctl -u "$SERVICE_NAME" -n 30 --no-pager || true
  die "El servicio no quedó activo. Revisa el log anterior."
}

start_proxy() {
  info "Arrancando $PROXY_SERVICE_NAME"
  systemctl restart "$PROXY_SERVICE_NAME"
  local attempt
  for attempt in 1 2 3 4 5; do
    sleep 1
    if systemctl is-active --quiet "$PROXY_SERVICE_NAME"; then
      info "Motor de proxy activo"
      return 0
    fi
  done
  systemctl --no-pager --full status "$PROXY_SERVICE_NAME" || true
  journalctl -u "$PROXY_SERVICE_NAME" -n 30 --no-pager || true
  die "El motor de proxy no quedó activo. Revisa el log anterior."
}

print_summary() {
  local port
  port="$(
    "$APP_DIR/venv/bin/python" - "$APP_DIR/.env" <<'PY'
import os
import sys

from dotenv import load_dotenv

load_dotenv(sys.argv[1], override=True)
print(os.getenv("APP_PORT", "8080"))
PY
  )"
  [ -n "$port" ] || port="8080"
  cat <<EOF

Instalación completada.
  Servicio   : $SERVICE_NAME
  Código     : $APP_DIR
  Entorno    : $APP_DIR/.env (root:$SERVICE_USER, 0640)
  GUI        : http://<host>:$port/login
  Estado     : systemctl status $SERVICE_NAME
  Logs       : journalctl -u $SERVICE_NAME -f
  Actualizar : sudo $SCRIPT_DIR/install.sh install
  Desinstalar: sudo $SCRIPT_DIR/install.sh uninstall [--purge]

EOF
  if [ "$INSTALL_PROXY" -eq 1 ]; then
    printf '  Motor      : %s (TCP relay)\n' "$PROXY_SERVICE_NAME"
    printf '  Logs motor : journalctl -u %s -f\n' "$PROXY_SERVICE_NAME"
  fi
}

uninstall_service() {
  info "Parando y deshabilitando $SERVICE_NAME"
  systemctl stop "$SERVICE_NAME" 2>/dev/null || true
  systemctl disable "$SERVICE_NAME" 2>/dev/null || true
  rm -f "$UNIT_PATH"

  info "Parando y deshabilitando $PROXY_SERVICE_NAME"
  systemctl stop "$PROXY_SERVICE_NAME" 2>/dev/null || true
  systemctl disable "$PROXY_SERVICE_NAME" 2>/dev/null || true
  rm -f "$PROXY_UNIT_PATH"

  systemctl daemon-reload
  if [ "$PURGE" -eq 1 ]; then
    [ "$APP_DIR" != "/" ] || die "APP_DIR inválido"
    info "Purgando $APP_DIR y usuario $SERVICE_USER"
    rm -rf -- "$APP_DIR"
    userdel "$SERVICE_USER" 2>/dev/null || true
    groupdel "$SERVICE_USER" 2>/dev/null || true
  else
    info "Se conservan $APP_DIR y el usuario $SERVICE_USER (usa --purge para eliminarlos)."
  fi
}

main() {
  parse_args "$@"
  case "$MODE" in
    status)
      systemctl --no-pager --full status "$SERVICE_NAME" || true
      if [ -f "$PROXY_UNIT_PATH" ]; then
        systemctl --no-pager --full status "$PROXY_SERVICE_NAME" || true
      fi
      ;;
    uninstall)
      require_root
      uninstall_service
      ;;
    install)
      require_root
      validate_inputs
      ensure_service_user
      sync_code
      ensure_venv
      verify_install
      install_env_file
      validate_config
      fix_permissions
      render_unit
      if [ "$INSTALL_PROXY" -eq 1 ]; then
        render_proxy_unit
      fi
      systemctl daemon-reload
      systemctl enable "$SERVICE_NAME" >/dev/null
      if [ "$INSTALL_PROXY" -eq 1 ]; then
        systemctl enable "$PROXY_SERVICE_NAME" >/dev/null
      fi
      if [ "$START_SERVICE" -eq 1 ]; then
        start_service
        if [ "$INSTALL_PROXY" -eq 1 ]; then
          start_proxy
        fi
      else
        info "Servicios habilitados sin arrancar (--no-start)."
      fi
      print_summary
      ;;
  esac
}

main "$@"

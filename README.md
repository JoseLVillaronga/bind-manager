# bind-manager

GUI web para gestionar servicios publicados desde `127.0.0.1` hacia `0.0.0.0`
mediante un proxy reverso transparente.

**Estado: fase 1.** GUI con autenticación de `admin` y de cuentas normales,
guard de red para `admin`, gestión de usuarios y auditoría. El proxy-engine es
un proceso independiente (fase 2) y comparte únicamente MongoDB con la GUI.

Roles:

| Rol | Acceso |
|---|---|
| `admin` | Dashboard y gestión de usuarios. Solo desde `LOCAL_NET`. |
| `user` | Solo dashboard. Sin gestión de cuentas. |

## Arquitectura en una frase

Dos procesos, una base de datos:

| Proceso | Responsabilidad | Tecnología |
|---|---|---|
| `web` | GUI, autenticación, CRUD de usuarios | Gunicorn (`gthread`) + Flask |
| `proxy-engine` (fase 2) | Sockets públicos y relay por puerto | Proceso único supervisado (systemd) |
| `mongod` | Estado compartido | MongoDB |

Regla: el proxy **nunca** corre dentro de Gunicorn. El filtrado de IPs debe
ejecutarse en el relay, que es quien ve la IP real del cliente.

## Requisitos

- Python 3.12+
- MongoDB accesible
- Sin acceso a Internet en runtime: Tailwind, HTMX y Alpine están vendorizados
  en `src/bind_manager/static/vendor/`.

## Instalación

```bash
python3 -m venv venv
source venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Edita .env: APP_ADMIN_PASS, APP_SECRET_KEY, LOCAL_NET y MONGO_*
```

Genera la clave de sesión una sola vez:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Ejecución

Desarrollo:

```bash
flask --app wsgi run --debug
```

Producción (Gunicorn):

```bash
gunicorn -c deploy/gunicorn.conf.py wsgi:app
```

## Instalación como servicio (systemd)

Instalador idempotente. No sobrescribe un `.env` existente.

```bash
sudo deploy/install.sh install
sudo deploy/install.sh install --no-start
deploy/install.sh status
sudo deploy/install.sh uninstall            # conserva /opt/bind-manager y .env
sudo deploy/install.sh uninstall --purge    # elimina también código, usuario y .env
```

Qué hace `install`:

1. Crea usuario y grupo de sistema `bindmanager` si no existen.
2. Copia el código a `/opt/bind-manager` (sin `venv`, `.git`, `.env` ni tests).
3. Crea el venv e instala dependencias con `pip`.
4. Instala `.env` con permisos `0640 root:bindmanager`.
5. Valida la configuración con el mismo cargador de la aplicación (fail-fast).
6. Genera `/etc/systemd/system/bind-manager-web.service` desde la plantilla.
7. Habilita y arranca; comprueba `/healthz` si `curl` está disponible.

Opciones: `--app-dir`, `--user`, `--service`, `--env-source`, `--no-start`.
Para actualizar: `sudo deploy/install.sh install` (reinicia el servicio).

Precondiciones del host: `python3-venv`, `rsync`, `systemd` y red para `pip`.
Con `APP_PORT < 1024` la unidad ya concede `CAP_NET_BIND_SERVICE`; si usas un
puerto >= 1024, elimina esas dos directivas de la plantilla.

El `.env` debe usar líneas `CLAVE=valor`. Si un valor contiene espacios,
enciérralo entre comillas dobles: systemd y python-dotenv las eliminan.


## Variables de entorno

| Variable | Obligatoria | Descripción |
|---|---|---|
| `APP_PORT` | no (8080) | Puerto de la GUI |
| `APP_BIND_HOST` | no (`0.0.0.0`) | Interfaz de escucha de la GUI |
| `APP_ADMIN_PASS` | sí | Password del usuario reservado `admin` (mín. 8) |
| `APP_SECRET_KEY` | sí | Firma de sesión (mín. 32 caracteres) |
| `LOCAL_NET` | sí | Redes CIDR desde las que admin puede operar, separadas por comas |
| `TRUSTED_PROXIES` | no | CIDRs de proxies fiables para `X-Forwarded-For` |
| `APP_COOKIE_SECURE` | no (`false`) | `true` solo con HTTPS |
| `LOGIN_MAX_ATTEMPTS` | no (5) | Fallos antes del bloqueo temporal |
| `LOGIN_LOCKOUT_SECONDS` | no (900) | Duración del bloqueo |
| `MONGO_USER` / `MONGO_PASS` | sí | Credenciales MongoDB |
| `MONGO_HOST` | sí | `host[:puerto]` |
| `MONGO_DB` | sí | Base de datos |
| `MONGO_AUTH_SOURCE` | no (`admin`) | Auth source de MongoDB |

Sin `.env` válido la aplicación **no arranca**: el error nombra el campo exacto.

## Seguridad aplicada en fase 1

- `admin` vive en el entorno, no en MongoDB: no se puede borrar ni filtrar su hash.
- El nombre `admin` está reservado y el CRUD lo rechaza.
- Las cuentas normales se autentican contra MongoDB con hash scrypt; una cuenta
  deshabilitada no puede iniciar sesión.
- `LOCAL_NET` restringe **solo** al usuario `admin`. Las cuentas normales no.
- Login y **cada request** de `admin` revalidan que la IP de origen siga en `LOCAL_NET`.
- `X-Forwarded-For` se ignora salvo que la conexión venga de `TRUSTED_PROXIES`.
- Bloqueo temporal por **IP + usuario** tras `LOGIN_MAX_ATTEMPTS` fallos (contador
  en MongoDB, consistente entre workers y sin bloquear a otros usuarios del NAT).
- CSRF en todos los `POST`.
- Contraseñas de usuarios con hash scrypt (`werkzeug.security`).
- Eventos de login y guard de red en `audit_log`.

## Solución de problemas

- **El puerto no cambia después de editar `.env`:** una variable exportada en la
  shell tiene prioridad sobre `.env`. Ejecuta `unset APP_PORT APP_BIND_HOST` o
  abre un terminal nuevo. Gunicorn avisa al arrancar cuando detecta el desajuste.
- **`Permission denied` al arrancar:** `APP_PORT` es menor que 1024. Usa un
  puerto >= 1024 o concede `CAP_NET_BIND_SERVICE` (la unidad systemd ya lo hace).
- **Login en bucle:** `APP_COOKIE_SECURE=true` sobre HTTP impide guardar la cookie.
  Ponlo en `false` mientras pruebes sin TLS.
- **503 al abrir usuarios o iniciar sesión:** MongoDB no responde. Revisa
  `MONGO_HOST`, credenciales y el servicio `mongod`.
- **403 al entrar:** tu IP de origen no está en `LOCAL_NET` (solo aplica a `admin`).
  La lista admite varios CIDR separados por comas.
- **`Control server error: Permission denied`:** Gunicorn intenta usar
  `$HOME/.gunicorn`. Arranca con `XDG_RUNTIME_DIR` escribible o usa la unidad
  systemd, que ya crea `/run/bind-manager-web`.

## Tests

```bash
pytest
```

Usan `mongomock`: no requieren MongoDB real ni red.

## Estructura

```
src/bind_manager/
├── config.py          # validación fail-fast del entorno
├── storage.py         # índices MongoDB
├── auth/              # login, intentos, guard
├── users/             # repositorio, servicio, rutas
├── dashboard/
├── net/               # CIDR y resolución de IP real
├── audit/             # audit_log
├── shared/            # reloj, errores
├── templates/         # Jinja
└── static/            # css, js y vendor local
```

## Fase 2 (no incluida)

- Modelo `port_bindings` y UI de puertos.
- `proxy-engine`: relay L4 por binding, sockets propios, estado en MongoDB.
- Sin privilegios: `CAP_NET_BIND_SERVICE` solo si se publican puertos <1024.
- PROXY protocol opcional por servicio para conservar la IP del cliente.

## Fase 3 (no incluida)

- Listas blanca/negra manuales.
- Lista negra temporal automática por eventos de red, evaluada en el relay.

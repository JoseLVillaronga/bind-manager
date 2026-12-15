# bind-manager

GUI web para gestionar servicios publicados desde `127.0.0.1` hacia `0.0.0.0`
mediante un proxy reverso transparente.

**Estado: fase 3.** GUI con autenticación de `admin` y de cuentas normales,
guard de red para `admin`, gestión de usuarios, publicación de puertos con motor
de relay independiente, y listas de IP con bloqueo automático. Solo MongoDB se
comparte entre los procesos.

Roles:

| Rol | Acceso |
|---|---|
| `admin` | Dashboard, gestión de usuarios (alta, edición de rol/contraseña, toggle y baja), puertos y listas de IP. |
| `user` | Solo dashboard (sin datos internos de red, BD ni PID del motor). |

## Arquitectura en una frase

Dos procesos, una base de datos:

| Proceso | Responsabilidad | Tecnología |
|---|---|---|
| `web` | GUI, autenticación, CRUD de usuarios y bindings | Gunicorn (`gthread`) + Flask |
| `proxy-engine` | Listeners TCP públicos, relay y filtrado de IPs | Proceso único asyncio (systemd) |
| `mongod` | Estado compartido | MongoDB |

Regla: el proxy **nunca** corre dentro de Gunicorn. El filtrado de IPs se
ejecuta en el relay, que es quien ve la IP real del cliente.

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
python -m bind_manager.proxy
```

## Publicar un puerto

1. El servicio escucha en loopback. Compruébalo con `ss -ltnp | grep 127.0.0.1:8000`.
2. GUI → **Puertos** → **Nuevo binding**: nombre, `127.0.0.1`, `8000`, `0.0.0.0`, `18080`.
3. El motor lee MongoDB cada `PROXY_POLL_SECONDS` y abre el listener público.
4. Estado del binding (actualizado automáticamente en la GUI vía HTMX):
   - `publicado`: listener abierto (si hubo un fallo puntual de backend, el aviso se muestra en la tarjeta sin perder el estado).
   - `error`: el listener no pudo abrir el puerto público (puerto ocupado, permisos, etc.).
   - `motor detenido`: `bind-manager-proxy` detenido limpiamente o sin heartbeat reciente.

El motor es un proceso aparte. En producción se supervisa con systemd; en
desarrollo se arranca con `python -m bind_manager.proxy`.

## Listas de IP y auto-bloqueo

En **Listas de IP** (solo `admin`) se crean reglas manuales:

| Campo | Valores |
|---|---|
| Ámbito | `global` o `binding` |
| Tipo | `allow` o `deny` |
| CIDR | red válida, IPv4 o IPv6 |
| Caducidad | minutos; `0` = permanente |

Precedencia aplicada en el relay:

1. `allow` manual → permite.
2. `deny` manual → bloquea.
3. `deny` automático → bloquea.
4. Sin coincidencias → permite.

El motor carga las reglas junto con los bindings y las aplica antes de abrir la
conexión al backend. Cada bloqueo suma `hits` y deja un log `proxy.bloquear` con
IP, binding y motivo.

Auto-bloqueo: tras **10 fallos** (fallos de conexión al backend o excesos de
rate-limit) en **60 s** desde la misma IP, el motor crea una regla `deny` global
de 15 minutos (`source=auto`), visible y revocable desde la GUI. Todos los
parámetros `AUTO_BLOCK_*`, `PROXY_MAX_CONNECTIONS_PER_IP`, `PROXY_RATE_LIMIT_*`
y `PROXY_RETRY_SECONDS` se pueden configurar en vivo desde **Listas de IP** (se
aplican en ≤ `PROXY_POLL_SECONDS` sin reiniciar el motor; mientras no se guarden
en MongoDB, se muestran y aplican los valores de `.env`, y siempre se puede
restablecer a `.env`). Por defecto, cada binding limita a **20 conexiones
simultáneas por IP** y a **40 conexiones nuevas cada 10 s por IP** (`0` = sin
límite; las IPs en lista `allow` manual quedan exentas).

Notas:

- El bloqueo ocurre **tras aceptar el TCP** y antes de conectar al backend; el
  puerto sigue aceptando la conexión y la cierra. No se modifican reglas de kernel.
- El backend sigue viendo `127.0.0.1`; la IP real se evalúa en el relay (con
  normalización de direcciones IPv4-mapped IPv6 `::ffff:` en sockets dual-stack).
- Las IPs cubiertas por una regla `allow` manual no disparan auto-bloqueo.
- Al eliminar un binding se eliminan también sus reglas `scope="binding"`.
- Deshabilitar `AUTO_BLOCK_ENABLED` no borra las reglas automáticas existentes;
  revócalas desde la GUI.

## Instalación como servicio (systemd)

Instalador idempotente. Instala la GUI y el motor de proxy. No sobrescribe un
`.env` existente.

```bash
sudo deploy/install.sh install
sudo deploy/install.sh install --no-start
sudo deploy/install.sh install --no-proxy   # solo GUI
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
6. Genera las unidades `bind-manager-web.service` y `bind-manager-proxy.service`.
7. Habilita y arranca; comprueba `/healthz` si `curl` está disponible.

Opciones: `--app-dir`, `--user`, `--service`, `--env-source`, `--no-start`,
`--no-proxy`.
Para actualizar: `sudo deploy/install.sh install` (reinicia los servicios).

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
| `APP_SESSION_COOKIE_NAME` | no | Nombre de cookie de sesión (por defecto `bind_manager_<APP_PORT>_session`) |
| `LOGIN_MAX_ATTEMPTS` | no (5) | Fallos antes del bloqueo temporal |
| `LOGIN_LOCKOUT_SECONDS` | no (900) | Duración del bloqueo |
| `PROXY_POLL_SECONDS` | no (2) | Frecuencia de reconciliación del motor |
| `PROXY_CONNECT_TIMEOUT` | no (5) | Timeout al conectar al backend local |
| `PROXY_MAX_CONNECTIONS` | no (100) | Conexiones simultáneas por binding |
| `PROXY_MAX_CONNECTIONS_PER_IP` | no (20) | Conexiones simultáneas por IP y binding (`0` = sin límite) |
| `PROXY_RATE_LIMIT_COUNT` | no (40) | Nuevas conexiones permitidas por IP en la ventana (`0` = sin límite) |
| `PROXY_RATE_LIMIT_WINDOW_SECONDS` | no (10) | Ventana en segundos del rate-limit por IP |
| `PROXY_RETRY_SECONDS` | no (30) | Reintento tras fallo de bind |
| `AUTO_BLOCK_ENABLED` | no (`true`) | Activa el auto-bloqueo por fallos |
| `AUTO_BLOCK_THRESHOLD` | no (10) | Fallos necesarios para bloquear |
| `AUTO_BLOCK_WINDOW_SECONDS` | no (60) | Ventana de conteo de fallos |
| `AUTO_BLOCK_SECONDS` | no (900) | Duración del bloqueo automático |
| `MONGO_USER` / `MONGO_PASS` | sí | Credenciales MongoDB |
| `MONGO_HOST` | sí | `host[:puerto]` |
| `MONGO_DB` | sí | Base de datos |
| `MONGO_AUTH_SOURCE` | no (`admin`) | Auth source de MongoDB |
| `GUNICORN_WORKERS` | no (`2`) | Número de workers Gunicorn |
| `GUNICORN_THREADS` | no (`4`) | Hilos por worker Gunicorn (`gthread`) |
| `GUNICORN_TIMEOUT` | no (`60`) | Timeout de worker Gunicorn en segundos |
| `GUNICORN_ACCESS_LOG` | no (`-`) | Destino del log de acceso de Gunicorn |
| `GUNICORN_ERROR_LOG` | no (`-`) | Destino del log de error de Gunicorn |
| `GUNICORN_LOG_LEVEL` | no (`info`) | Nivel de log de Gunicorn |

Sin `.env` válido la aplicación **no arranca**: el error nombra el campo exacto.

## Seguridad aplicada

- `admin` vive en el entorno, no en MongoDB: no se puede borrar ni filtrar su hash.
- El nombre `admin` está reservado y el CRUD lo rechaza.
- Las cuentas normales se autentican contra MongoDB con hash scrypt; una cuenta
  deshabilitada no puede iniciar sesión.
- `LOCAL_NET` restringe **solo** al usuario reservado `admin` (definido por entorno). Las cuentas de MongoDB (rol `user` o `admin`) no dependen de `LOCAL_NET` y revalidan estado y rol en cada request.
- Login y **cada request** de `admin` revalidan que la IP de origen siga en `LOCAL_NET`.
- `X-Forwarded-For` se ignora salvo que la conexión venga de `TRUSTED_PROXIES`.
- Bloqueo temporal por **IP + usuario** tras `LOGIN_MAX_ATTEMPTS` fallos (contador
  en MongoDB, consistente entre workers y sin bloquear a otros usuarios del NAT).
- CSRF en todos los `POST`.
- La cookie de sesión usa un nombre único por puerto (`bind_manager_<puerto>_session`).
  Las cookies ignoran el puerto: un servicio publicado en el mismo host con una
  cookie `session` genérica sobrescribiría la sesión de la GUI.
- Contraseñas de usuarios con hash scrypt (`werkzeug.security`).
- Eventos de login, guard de red, usuarios, bindings y listas de IP en `audit_log`.
- El motor corre como usuario de sistema sin privilegios. `CAP_NET_BIND_SERVICE`
  solo se concede para publicar puertos < 1024.
- `local_host` debe ser loopback; se rechazan bindings a sí mismos (incluidos
  wildcard `0.0.0.0`/`::` en el mismo puerto) y el uso del puerto de la GUI como
  puerto público.
- El relay limita conexiones simultáneas, aplica timeout al backend y desacopla
  la E/S de MongoDB del event loop `asyncio`.
- Las reglas de IP se evalúan en el relay antes de conectar al backend; los
  bloqueos suman `hits` y se registran en el log.
- El auto-bloqueo crea reglas `deny` globales temporales, auditables y revocables.
- El filtrado no modifica el firewall del host.

## Solución de problemas

- **El puerto no cambia después de editar `.env`:** una variable exportada en la
  shell tiene prioridad sobre `.env`. Ejecuta `unset APP_PORT APP_BIND_HOST` o
  abre un terminal nuevo. Gunicorn avisa al arrancar cuando detecta el desajuste.
- **`Permission denied` al arrancar:** `APP_PORT` es menor que 1024. Usa un
  puerto >= 1024 o concede `CAP_NET_BIND_SERVICE` (la unidad systemd ya lo hace).
- **Login en bucle:** `APP_COOKIE_SECURE=true` sobre HTTP impide guardar la cookie.
  Ponlo en `false` mientras pruebes sin TLS.
- **La sesión se pierde al usar un servicio publicado:** las cookies se comparten
  entre puertos del mismo host. La GUI usa `bind_manager_<puerto>_session`; un
  servicio con cookie `session` ya no la pisa. Si ejecutas otra GUI en el mismo
  host, dale otro `APP_SESSION_COOKIE_NAME`.
- **`The CSRF session token is missing` (400):** el navegador no envió la cookie de
  sesión o usó una página vieja. Sobre HTTP, `APP_COOKIE_SECURE` debe ser `false`;
  acepta cookies para el host; recarga con Ctrl+Shift+R o usa una ventana de
  incógnito. El log de la GUI muestra `csrf.rechazado` con `cookie_presente=true/false`.
- **503 al abrir usuarios o iniciar sesión:** MongoDB no responde. Revisa
  `MONGO_HOST`, credenciales y el servicio `mongod`.
- **403 al entrar:** tu IP de origen no está en `LOCAL_NET` (solo aplica a `admin`).
  La lista admite varios CIDR separados por comas.
- **`Control server error: Permission denied`:** Gunicorn intenta usar
  `$HOME/.gunicorn`. Arranca con `XDG_RUNTIME_DIR` escribible o usa la unidad
  systemd, que ya crea `/run/bind-manager-web`.
- **Motor detenido:** `systemctl status bind-manager-proxy` y
  `journalctl -u bind-manager-proxy -n 50 --no-pager`.
- **Binding en `error` con `address already in use`:** otro proceso usa el puerto
  público. Cambia el puerto o detén el proceso.
- **`Permission denied` en el motor:** el puerto público es < 1024. Usa >= 1024
  o concede `CAP_NET_BIND_SERVICE` (la unidad ya lo hace).
- **La conexión se cierra al instante:** el backend local no escucha o rechazó la
  conexión. Comprueba `ss -ltn` y el estado del binding.
- **El cambio tarda en aplicarse:** el motor reconcilia cada
  `PROXY_POLL_SECONDS`. Revisa el heartbeat en el dashboard.
- **Una IP aparece bloqueada:** revisa **Listas de IP**; las reglas `automática`
  se revocan con el botón. En el log del motor busca `proxy.bloquear` con la IP.
- **Auto-bloqueo demasiado agresivo:** ajústalo en vivo desde **Listas de IP →
  Auto-bloqueo → Configurar** (o edita `AUTO_BLOCK_*` en `.env` si usas los
  valores por defecto).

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
├── bindings/          # modelo, servicio, repositorio y rutas de puertos
├── proxy/             # motor asyncio, relay y entrypoint
├── policy/            # reglas de IP, evaluador y auto-bloqueo
├── dashboard/
├── net/               # CIDR y resolución de IP real
├── audit/             # audit_log
├── shared/            # reloj, errores
├── templates/         # Jinja
└── static/            # css, js y vendor local
```

## Fuera de alcance actual (posibles fases futuras)

- PROXY protocol opcional por servicio para conservar la IP del cliente en el backend.
- Bindings UDP.
- Edición in-place de bindings y reglas de IP.

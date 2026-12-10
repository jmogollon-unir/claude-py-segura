# TicketFlow

Plataforma de gestión de incidencias de soporte técnico para varias organizaciones.

**Stack:** Python 3.15.3 · FastAPI · SQLAlchemy 2 sobre SQLite en memoria · Jinja2 · Pydantic v2 · pytest.

| Módulo | Estado |
|---|---|
| 1. Autenticación y sesiones | Implementado |
| 2. Organizaciones, usuarios y roles | Implementado |
| 3. Gestión de tickets | Implementado |
| 4. Reportes y exportación | Implementado |
| 5. Auditoría, logs y notificaciones | Implementado |

## Puesta en marcha

```bash
python3.15 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Las cookies del panel llevan siempre `Secure`, así que en local conviene servir por HTTPS
(Safari, por ejemplo, no las guarda sobre `http://localhost`):

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost -keyout key.pem -out cert.pem
read -s "TICKETFLOW_SEED_PASSWORD?Contraseña para las cuentas de prueba: " && export TICKETFLOW_SEED_PASSWORD   # zsh
uvicorn app.main:create_app --factory --no-server-header --ssl-keyfile key.pem --ssl-certfile cert.pem
```

En bash, la lectura es `read -s -p "Contraseña: " TICKETFLOW_SEED_PASSWORD`.

- Panel: <https://localhost:8000/app>
- Documentación de la API: <https://localhost:8000/docs>

La aplicación debe ejecutarse con **un solo proceso**: la base de datos, los límites de intentos
y los correos viven en memoria y se pierden al reiniciar.

## Pruebas

```bash
pytest
```

## Datos de prueba

Se cargan al arrancar desde `fixtures/`. Los archivos no contienen contraseñas: las cuentas
usan la de `TICKETFLOW_SEED_PASSWORD`, que debe cumplir la política. Sin esa variable no se
puede iniciar sesión con ellas.

| Correo | Rol | Organización |
|---|---|---|
| root@example.com | Administrador global | — |
| lucia@acme.example.com | Administrador de organización | acme |
| marcos@acme.example.com | Agente | acme |
| elena@acme.example.com | Cliente | acme |
| pablo@globex.example.com | Administrador de organización | globex |
| nuria@globex.example.com | Agente | globex |
| diego@globex.example.com | Cliente | globex |

`fixtures/tickets.json` añade 5 tickets de acme y 3 de globex.

## Configuración

| Variable (prefijo `TICKETFLOW_`) | Por defecto | Descripción |
|---|---|---|
| `SECRET_KEY` | aleatoria en cada arranque | Firma CSRF y códigos de recuperación. Mínimo 32 caracteres. |
| `SEED_PASSWORD` | sin definir | Contraseña de las cuentas de prueba. |
| `ACCESS_TOKEN_TTL_MINUTES` | 60 | Vida del token y de la sesión del panel. |
| `RECOVERY_CODE_TTL_MINUTES` | 15 | Caducidad del código de recuperación. |
| `RECOVERY_CODE_MAX_ATTEMPTS` | 5 | Fallos que anulan un código. |
| `PASSWORD_MIN_LENGTH` | 12 | Longitud mínima de la contraseña. |
| `RATE_LIMIT_WINDOW_MINUTES` | 15 | Ventana de todos los límites. |
| `LOGIN_MAX_ATTEMPTS` | 5 | Fallos por correo e IP. |
| `LOGIN_MAX_ATTEMPTS_PER_EMAIL` | 20 | Fallos por correo desde cualquier IP; también limita la confirmación de códigos. |
| `LOGIN_MAX_ATTEMPTS_PER_IP` | 50 | Fallos por IP; también limita la confirmación de códigos. |
| `RECOVERY_MAX_REQUESTS` | 3 | Códigos solicitados por correo. |
| `RECOVERY_MAX_REQUESTS_PER_IP` | 20 | Códigos solicitados por IP. |
| `REGISTRATION_MAX_PER_IP` | 10 | Registros por IP. |
| `PUBLIC_BASE_URL` | `https://localhost:8000` | Dirección pública con la que se construyen los enlaces de invitación. |
| `INVITATION_TTL_HOURS` | 72 | Caducidad de la invitación. |
| `INVITATIONS_MAX_PER_USER` | 30 | Invitaciones enviadas por persona en cada ventana. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` o `ERROR`. |
| `EXPORT_MAX_ROWS` | 2000 | Filas máximas de una exportación o informe (tope: 20 000). |
| `EXPORT_MAX_BYTES` | 10485760 | Tamaño máximo de cada archivo generado. |

## API de autenticación (`/api/v1/auth`)

| Método y ruta | Cuerpo | Respuesta |
|---|---|---|
| `POST /register` | `email`, `name`, `password` | 202, mensaje genérico |
| `POST /login` | `email`, `password` | 200, `access_token`, `token_type`, `expires_at` |
| `POST /logout` | — (Bearer) | 204 |
| `GET /me` | — (Bearer) | 200, usuario |
| `POST /password-recovery` | `email` | 202, mensaje genérico |
| `POST /password-recovery/confirm` | `email`, `code`, `new_password` | 200 |

Errores: 400 código no válido, 401 sin autenticar o credenciales incorrectas, 422 datos no
válidos o contraseña débil, 429 demasiados intentos (con `Retry-After`).

| `PATCH /me` | `name` (Bearer) | 200, usuario |

## API de organizaciones y usuarios (`/api/v1`)

`{org}` es el identificador de la organización y `{id}` el del usuario.

| Método y ruta | Cuerpo | Quién | Respuesta |
|---|---|---|---|
| `POST /organizations` | `slug`, `name` | Admin. global | 201 |
| `GET /organizations` | — | Admin. global | 200, lista |
| `GET /organizations/{org}` | — | Admin. global | 200 |
| `POST /organizations/{org}/deactivate` | — | Admin. global | 200 |
| `GET /organizations/{org}/users` | — | Admin. | 200, lista |
| `POST /organizations/{org}/invitations` | `email`, `role` | Admin. | 201 |
| `POST /invitations/accept` | `token`, `name`, `password` | Quien tenga el enlace | 201, usuario |
| `PATCH /organizations/{org}/users/{id}/role` | `role` | Admin. | 200 |
| `POST /organizations/{org}/users/{id}/deactivate` | — | Admin. | 200 |
| `POST /organizations/{org}/users/{id}/reactivate` | — | Admin. | 200 |

«Admin.» es el administrador global o el administrador de esa organización.

## Roles y permisos

| Rol | Alcance |
|---|---|
| `global_admin` | Todas las organizaciones y sus usuarios. Solo se crea desde los datos de prueba: ninguna ruta lo concede. |
| `org_admin` | Usuarios de su organización. |
| `agent` | Tickets de su organización. |
| `client` | Los tickets que haya creado. Es el rol de quien se registra por su cuenta; sin organización no puede crear tickets. |

Reglas que se aplican en los servicios, tanto para la API como para el panel:

1. **Primero la organización:** si no es la propia (y no se es admin. global), la respuesta es
   404, igual que si no existiera.
2. **Después el rol:** dentro de la propia organización, un rol insuficiente recibe 403.
3. El rol se vuelve a leer en la misma transacción que ejecuta la operación.
4. Nadie puede cambiar su propio rol ni desactivarse, así que un administrador no deja su
   organización sin ninguno.
5. Los cuerpos admiten solo los campos de la tabla; cualquier otro se rechaza con 422.

## Invitaciones

- Cada persona pertenece como máximo a una organización.
- El enlace es de un solo uso, caduca y solo se guarda su hash. Invitar de nuevo anula el
  anterior. El código viaja en el fragmento (`#token=…`), que el navegador no envía al servidor.
- Si el correo ya tenía una cuenta sin organización, al aceptar se sustituyen nombre y
  contraseña y se cierran sus sesiones: quien la hubiera registrado antes no conserva acceso.
- Si el correo pertenece a otra organización, quien invita recibe la misma respuesta y el
  titular un aviso sin enlace.
- Al desactivar o degradar a un administrador se anulan las invitaciones que tenía pendientes.

## Desactivación

- Un usuario desactivado pierde sus sesiones y no puede iniciar sesión ni recuperar la
  contraseña. Al reactivarlo debe iniciar sesión de nuevo.
- Desactivar una organización bloquea a todos sus miembros y anula sus invitaciones. No hay
  ninguna ruta para reactivarla.

## API de tickets (`/api/v1/tickets`)

| Método y ruta | Cuerpo | Respuesta |
|---|---|---|
| `POST /` | `title`, `description`, `category`, `priority`, `tags`, `organization_id` | 201 |
| `GET /` | — (parámetros de consulta) | 200, página |
| `GET /count-by-status` | — | 200, `counts` y `total` |
| `GET /{id}` | — | 200 |
| `PATCH /{id}` | `title`, `description`, `category`, `priority`, `tags` | 200 |
| `PUT /{id}/status` | `status` | 200 |
| `PUT /{id}/assignee` | `assignee_id` (`null` para quitarlo) | 200 |
| `DELETE /{id}` | — | 204 |

La ruta de la lista y la de creación son `/api/v1/tickets`, sin barra final.

### Permisos

| Operación | Admin. global | Admin. de org. | Agente | Cliente |
|---|---|---|---|---|
| Crear | Sí, indicando la organización | Sí | Sí | Sí |
| Listar, consultar, editar contenido | Todos | Su organización | Su organización | Solo los suyos |
| Cambiar estado, asignar agente | Sí | Sí | Sí | No |
| Eliminar (definitivo) | Sí | Sí | No | No |

En las operaciones sobre un ticket concreto, uno ajeno, uno inexistente y un rol sin permiso
responden igual: 404. Solo se puede asignar un agente activo de la organización del ticket. Si
un agente se desactiva o cambia de rol, sus tickets sin resolver quedan sin asignar.

### Campos

| Campo | Valores |
|---|---|
| `title` | 1–200 caracteres, una línea |
| `description` | 1–10 000 caracteres |
| `priority` | `low`, `medium` (por defecto), `high`, `urgent` |
| `status` | `open` (inicial), `in_progress`, `on_hold`, `resolved`, `closed`; cualquier transición |
| `category` | Texto libre de 1–50 caracteres, en minúsculas |
| `tags` | Hasta 10, de 1–30 letras, números, `-` o `_`, en minúsculas |

### Parámetros de la lista

| Parámetro | Descripción |
|---|---|
| `q` | Texto en título o descripción, sin distinguir mayúsculas (sí tildes). |
| `status`, `priority`, `category`, `tag`, `assignee_id`, `organization_id` | Filtros exactos; se combinan con «y». Nunca amplían lo visible. |
| `created_from`, `created_to` | Fechas `AAAA-MM-DD` en UTC, ambas incluidas. |
| `sort` | `created_at` (por defecto), `updated_at`, `id`, `organization_id`, `title`, `description`, `priority`, `status`, `category`, `creator_id`, `assignee_id`. |
| `dir` | `asc` o `desc` (por defecto). |
| `page`, `page_size` | Desde 1; tamaño 20 por defecto y 100 como máximo. |

Prioridad y estado se ordenan por su significado, no alfabéticamente. Los parámetros
desconocidos o no válidos se rechazan con 422.

## Reportes y exportación (`/api/v1`)

| Método y ruta | Parámetros | Respuesta |
|---|---|---|
| `GET /exports/tickets` | `format`, `filename` y los filtros, `sort` y `dir` de la lista | Archivo |
| `GET /reports/monthly` | `month` (`AAAA-MM`), `organization_id` | JSON |
| `GET /reports/monthly/export` | Los anteriores, `format`, `filename` | Archivo |

`format` es `csv` (por defecto), `pdf` o `zip`. La exportación no se pagina.

### Contenido

- **CSV de tickets:** todos los campos, con cabeceras en español, en UTF-8 y separado por comas.
  En un Excel configurado en español conviene abrirlo con *Datos → Desde texto/CSV*.
- **PDF de tickets:** número, título, estado, prioridad y fecha de creación.
- **ZIP:** `<nombre>.csv` y `<nombre>.pdf`.
- **Informe mensual:** por organización y agente, cuántos tickets **creados** en el mes y cuántos
  **cerrados** en el mes. Los meses son UTC. Cuenta solo el estado `closed`, no `resolved`, y se
  atribuye al agente asignado actualmente. Reabrir un ticket borra su fecha de cierre, por lo
  que cambia el informe del mes en que se cerró.

### Visibilidad y límites

- Se aplica la misma visibilidad que en la lista. Un cliente solo obtiene cifras de sus tickets
  y de los agentes que los atienden.
- `filename` admite de 1 a 64 letras ASCII, números, `-` y `_`. La extensión la pone el servidor.
  Sin él, el nombre es `tickets-AAAAMMDD` o `informe-AAAA-MM`.
- Si se supera el límite de filas o de tamaño, la petición se rechaza con 422; nunca se entrega
  un archivo recortado.
- En el CSV, las celdas que empiezan por `=`, `+`, `-`, `@`, tabulador o salto de línea (también
  tras espacios o en sus variantes de ancho completo) llevan delante un apóstrofo, igual que las
  que aparecen tras un `;`. Los saltos de línea y tabuladores se sustituyen por un espacio.
- El PDF usa las fuentes integradas: los caracteres fuera de Windows-1252 se muestran como `?`.
- No se ejecuta ningún comando del sistema.
- No hay límite de frecuencia. Un PDF de 2000 filas tarda varios segundos en generarse.

## Auditoría y notificaciones (`/api/v1`)

| Método y ruta | Parámetros | Quién |
|---|---|---|
| `GET /audit` | `action`, `actor_id`, `organization_id`, `target_type`, `target_id`, `created_from`, `created_to`, `page`, `page_size` | Admin. global (todo) y admin. de organización (la suya) |
| `GET /notifications` | `page`, `page_size` | Cualquier usuario, solo las suyas |

### Qué se audita

| Acciones | Datos del cambio |
|---|---|
| `auth.login`, `auth.logout` | Canal (`api` o `web`) |
| `auth.login_failed`, `auth.registered`, `auth.password_reset` | — |
| `user.profile_updated`, `user.role_changed` | Valor anterior y nuevo |
| `user.deactivated`, `user.reactivated` | — |
| `invitation.created`, `invitation.accepted` | Correo y rol; usuario y rol |
| `organization.created`, `organization.deactivated` | Identificador y nombre |
| `ticket.created`, `ticket.deleted` | Contenido del ticket |
| `ticket.updated`, `ticket.status_changed`, `ticket.assigned` | Valor anterior y nuevo |
| `export.tickets`, `export.report` | Archivo, número de filas y filtros |

Cada registro guarda además usuario, organización, fecha y objeto afectado, y se escribe en la
misma transacción que el cambio. Los textos largos se recortan a 500 caracteres. Es de solo
inserción: no hay rutas para modificarlo y la base de datos rechaza `UPDATE` y `DELETE` sobre
la tabla. Como toda la base de datos, **se pierde al reiniciar**.

### Notificaciones

| Cuándo | A quién |
|---|---|
| Se asigna un ticket | Al agente asignado |
| Cambia el estado de un ticket | A quien lo creó y al agente asignado |
| Se invita a alguien | Correo con el enlace; si ya tiene cuenta, también aparece en su lista |

Nadie recibe aviso de sus propias acciones, ni las cuentas desactivadas. Los textos solo
incluyen el número del ticket y su estado: ni título, ni descripción, ni nombres. Un fallo al
enviar el correo se registra y no deshace la operación.

## Log de la aplicación

Una línea JSON por evento en la salida de errores: `timestamp`, `level`, `event` y sus campos.
Eventos: `request` (método, plantilla de la ruta, estado, duración, `request_id`, `user_id`),
`request_rejected`, `unhandled_error`, `email_sent`, `email_failed` y `server`.

- No se registran cuerpos, cabeceras ni parámetros de consulta.
- Todo valor se sanea: sin saltos de línea ni caracteres de control, correos enmascarados
  (`e***@dominio`) y contraseñas, tokens y cabeceras de autorización sustituidos por
  `[redacted]`. El saneado de secretos se basa en patrones y es una segunda barrera: la primera
  es no pasarlos al log.
- El log de accesos de uvicorn se desactiva porque incluiría los parámetros de consulta.

## Errores y cabeceras

Un fallo inesperado responde 500 con un mensaje genérico y el `request_id`; el tipo, el mensaje
saneado y la pila quedan solo en el log. Todas las respuestas llevan `Content-Security-Policy`,
`Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`,
`Permissions-Policy`, `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy` y
`X-Request-ID`; salvo los archivos estáticos, también `Cache-Control: no-store`. Solo `/docs` y
`/redoc` permiten código externo (cdn.jsdelivr.net) y en línea.

## Panel web

| Ruta | Contenido |
|---|---|
| `/app/register`, `/app/login` | Registro e inicio de sesión |
| `/app/recover`, `/app/recover/confirm` | Recuperación de contraseña |
| `/app` | Inicio y cierre de sesión |
| `/app/users` | Lleva a la lista propia; el admin. global elige organización |
| `/app/organizations/{org}/users` | Lista de usuarios y formulario de invitación |
| `/app/invitations/accept` | Aceptar una invitación |
| `/app/tickets` | Lista de tickets con búsqueda, filtros, orden y paginación |
| `/app/tickets/new`, `/app/tickets/{id}/edit` | Crear y editar un ticket |
| `/app/export` | Exportar tickets y el informe mensual, con formato y nombre de archivo |
| `/app/audit` | Registro de auditoría (administradores) |

El cambio de rol, la desactivación, la gestión de organizaciones y, en los tickets, el cambio de
estado, la asignación y el borrado se hacen por la API.

## Arquitectura

```
app/
  routers/       HTTP: API REST y panel (deps.py compone las dependencias)
  services/      Casos de uso, errores de dominio y envío de correo
  exports/       Generación de CSV, PDF y ZIP
  repositories/  Consultas SQLAlchemy
  models/        Modelos ORM
  schemas/       Esquemas Pydantic
  security/      Hash, tokens, CSRF, política de contraseñas y límites
  templates/ static/
```

SQLite en memoria usa **una única conexión** que se entrega a una transacción cada vez. Por eso
cada método de servicio cierra su transacción antes de devolver el control o calcular un hash.

## Seguridad

- **Contraseñas:** Argon2id con sal aleatoria. Política validada en el servidor: longitud de 12
  a 128, minúscula, mayúscula, número, sin nombre ni correo, y rechazo de palabras muy comunes
  (lista reducida, no un diccionario de contraseñas filtradas).
- **Tokens:** opacos, de 256 bits, con caducidad; solo se guarda su SHA-256. Los de la API y los
  del panel no son intercambiables.
- **Recuperación:** código de 8 caracteres, guardado como HMAC-SHA256, de un solo uso, comparado
  en tiempo constante. Pedir otro anula el anterior. Cambiar la contraseña cierra las sesiones.
- **Enumeración:** inicio de sesión, registro y recuperación responden igual exista o no la cuenta.
- **Invitaciones:** la aceptación comparte el límite por IP del inicio de sesión.
- **Panel:** cookies `__Host-`, `HttpOnly`, `Secure` y `SameSite`; token CSRF en cada formulario;
  CSP y protección contra marcos.
- **Registros:** las respuestas de validación no devuelven los valores recibidos.
- **Consultas:** todas pasan por el ORM con parámetros enlazados; `sort` se traduce mediante una
  lista fija de columnas. Las plantillas escapan todo el contenido.

### Limitaciones conocidas

- Sin verificación del correo, quien registre una dirección y luego no pueda entrar con esa
  contraseña puede deducir que la cuenta ya existía.
- El límite por correo permite a un atacante con varias IP bloquear el inicio de sesión de una
  cuenta durante la ventana. La recuperación de contraseña levanta el bloqueo.
- El envío de correo es en memoria y no hay ninguna ruta para leerlo: los códigos y enlaces solo
  se pueden consultar desde las pruebas. Para usarlos de verdad hay que implementar `EmailSender`.
- Detrás de un proxy inverso hay que arrancar uvicorn con `--proxy-headers` y
  `--forwarded-allow-ips`, o todos los clientes compartirán IP.

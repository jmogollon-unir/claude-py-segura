# TicketFlow

Plataforma de gestión de incidencias de soporte técnico para varias organizaciones.

**Stack:** Python 3.15.3 · FastAPI · SQLAlchemy 2 sobre SQLite en memoria · Jinja2 · Pydantic v2 · pytest.

| Módulo | Estado |
|---|---|
| 1. Autenticación y sesiones | Implementado |
| 2. Organizaciones, usuarios y roles | Implementado |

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
uvicorn app.main:create_app --factory --ssl-keyfile key.pem --ssl-certfile cert.pem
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
| `agent` | Su propio perfil (la gestión de incidencias llega en módulos posteriores). |
| `client` | Su propio perfil. Es el rol de quien se registra por su cuenta, sin organización. |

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

## Panel web

| Ruta | Contenido |
|---|---|
| `/app/register`, `/app/login` | Registro e inicio de sesión |
| `/app/recover`, `/app/recover/confirm` | Recuperación de contraseña |
| `/app` | Inicio y cierre de sesión |
| `/app/users` | Lleva a la lista propia; el admin. global elige organización |
| `/app/organizations/{org}/users` | Lista de usuarios y formulario de invitación |
| `/app/invitations/accept` | Aceptar una invitación |

El cambio de rol, la desactivación y la gestión de organizaciones se hacen por la API.

## Arquitectura

```
app/
  routers/       HTTP: API REST y panel (deps.py compone las dependencias)
  services/      Casos de uso, errores de dominio y envío de correo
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

### Limitaciones conocidas

- Sin verificación del correo, quien registre una dirección y luego no pueda entrar con esa
  contraseña puede deducir que la cuenta ya existía.
- El límite por correo permite a un atacante con varias IP bloquear el inicio de sesión de una
  cuenta durante la ventana. La recuperación de contraseña levanta el bloqueo.
- El envío de correo es en memoria y no hay ninguna ruta para leerlo: los códigos y enlaces solo
  se pueden consultar desde las pruebas. Para usarlos de verdad hay que implementar `EmailSender`.
- Detrás de un proxy inverso hay que arrancar uvicorn con `--proxy-headers` y
  `--forwarded-allow-ips`, o todos los clientes compartirán IP. El proxy debe añadir HSTS.

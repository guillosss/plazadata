# Arquitectura y seguridad de PlazaData

## 1. Arquitectura por capas

```
api.py                      punto de entrada (uvicorn api:app)
plazadata/
  config.py                 configuración leída del entorno (sin secretos en el código)
  logging_conf.py           registro en JSON con identificador de solicitud
  db.py                     motor y esquema (SQLAlchemy Core; SQLite local, PostgreSQL en la nube)
  domain.py                 reglas puras: mercados, unidades, variación, lista cerrada de eventos
  schemas.py                contratos Pydantic: valida TODA entrada y define las salidas
  repositories.py           acceso a datos: aquí vive todo el SQL, siempre parametrizado
  services.py               lógica de negocio: no sabe de HTTP ni de SQL
  cuentas.py                cuentas de usuario: registro, ingreso (Argon2id), sesiones y preferencias por usuario
  comunidad.py              comunidad de proveedores: opiniones por restaurante, reportes y moderación
  informes.py               informes del emprendimiento (actividad, retención, embudo, metas) a partir de datos anónimos
  actualizacion.py          actualización automática desde el DANE en segundo plano, con historial
  security.py               límite de ritmo, IP del cliente, autenticación del administrador, cabeceras
  errors.py                 manejo de errores predecible (sin trazas hacia el cliente)
  api/                      rutas delgadas: validan, llaman al servicio y responden
  etl/                      transform.py (validación), load.py (carga idempotente), dane.py (cliente SOAP con reintentos)
  main.py                   create_app(settings): arma la aplicación e inyecta las dependencias
tests/                      139 pruebas (unitarias, integración, seguridad, cuentas, comunidad e informes)
```

Regla de dependencias: `api → services → repositories → db`. El dominio no depende de nada.
`create_app(settings)` recibe la configuración por parámetro: cada prueba crea su propia aplicación con una base temporal.

## 2. Hallazgos de la revisión y cómo se resolvieron

| # | Hallazgo en la versión anterior | Riesgo | Solución |
|---|---|---|---|
| 1 | La clave de administrador viajaba en la URL (`?clave=`) | Alto: queda en registros del servidor, historial y cabecera Referer | Cabecera `X-Admin-Key`; la URL ya no se acepta; la página no guarda la clave |
| 2 | Sin protección contra fuerza bruta en el resumen privado | Alto | 5 intentos fallidos por IP → bloqueo de 15 minutos; clave mínima de 16 caracteres |
| 3 | Límite de ritmo por el identificador que envía el cliente | Medio: se evadía rotando el identificador | Límite por IP, con la IP obtenida solo de proxies de confianza |
| 4 | El diccionario del límite de ritmo crecía sin tope | Medio: agotamiento de memoria | Estructura acotada que descarta las claves más antiguas, segura entre hilos |
| 5 | Sin cabeceras de seguridad; scripts y estilos en línea | Medio: XSS, clickjacking | CSP estricta sin `unsafe-inline`, `X-Frame-Options`, `nosniff`, `Referrer-Policy`, HSTS; JS y CSS en archivos propios |
| 6 | Valores de `localStorage` insertados en el HTML sin validar | Bajo: XSS local | Todo lo leído del navegador se valida por tipo, tamaño y rango |
| 7 | Comodines `%` y `_` de la búsqueda controlados por el usuario | Bajo: consultas amplias | Escape de comodines (`LIKE ... ESCAPE`) |
| 8 | Sin límite de tamaño del cuerpo de las solicitudes | Medio: agotamiento de memoria | Rechazo por `Content-Length` (8 KB) antes de leer el cuerpo |
| 9 | Los errores de validación devolvían el valor recibido | Bajo: reflejo de entradas | Respuesta con el campo y el mensaje, sin el valor |
| 10 | Una consulta por producto (N+1) | Rendimiento | Una sola consulta con función de ventana |
| 11 | Documentación interactiva pública | Bajo: exposición de la superficie | Oculta con `ENTORNO=produccion` |
| 12 | Dependencias sin versión | Medio: cambios incompatibles, cadena de suministro | Rangos por versión mayor; pruebas en integración continua |
| 13 | Análisis de XML del DANE con valores por defecto | Medio: XXE, expansión de entidades | Sin DTD, sin entidades y sin recursos externos; https obligatorio; validación de la forma de la respuesta |
| 14 | Sin reintentos ante fallos del DANE o de la base | Resiliencia | Reintentos con retroceso exponencial; `pool_pre_ping`; 503 con `Retry-After`; el panel muestra los últimos datos guardados |
| 15 | Registros de texto sin correlación | Auditoría | JSON con `request_id`, eventos de seguridad e IP convertida en huella no reversible |
| 16 | Todo en un archivo, sin pruebas | Mantenibilidad | Capas con inyección de dependencias y pruebas automáticas (105 con las de cuentas) |

## 3. Correspondencia con OWASP Top 10 (2021)

| Categoría | Estado |
|---|---|
| A01 Control de acceso | `/api/admin/*` exige clave en cabecera, con bloqueo por intentos. `/api/cuenta/*` exige sesión, y toda consulta filtra por el `usuario_id` de la sesión (un usuario no puede leer ni cambiar datos de otro; hay prueba automática). El resto son datos públicos del DANE. |
| A02 Fallos criptográficos | Contraseñas con Argon2id (`argon2-cffi`), con actualización del hash si cambian los parámetros. La base guarda la huella SHA-256 del token de sesión, no el token. HTTPS lo da el proveedor; se envía HSTS. |
| A03 Inyección | SQL siempre con parámetros enlazados; comodines de LIKE escapados; salida HTML escapada; CSP sin scripts en línea. |
| A04 Diseño inseguro | Listas cerradas (eventos, mercados), límites de tamaño y de ritmo, mínimo privilegio en los flujos de GitHub. |
| A05 Configuración insegura | Cabeceras de seguridad, documentación oculta en producción, sin CORS (mismo origen), hosts permitidos opcionales. |
| A06 Componentes vulnerables | Rangos de versión. Pendiente: archivo de bloqueo con hashes y revisión periódica (`pip-audit`). |
| A07 Autenticación | Sesión en cookie `HttpOnly; SameSite=Lax` (y `Secure` en producción) con token aleatorio de 256 bits y 30 días de vigencia; cerrar sesión la invalida en el servidor. Contraseña de 10 a 128 caracteres. Bloqueo de 15 minutos tras 10 contraseñas erróneas por IP; 5 registros por hora por IP. El ingreso responde igual y tarda lo mismo si el correo no existe. Anti-CSRF: cabecera `X-PlazaData` obligatoria en las escrituras. |
| A08 Integridad de datos | Los datos del DANE se validan (estructura, rangos, fechas) antes de cargarlos; carga en una transacción. |
| A09 Registro y monitoreo | Registro estructurado de accesos y eventos de seguridad. Pendiente: alertas automáticas. |
| A10 SSRF | La única URL externa es fija (servicio del DANE) y se exige https. |

## 3b. Comunidad de proveedores: decisiones de seguridad y responsabilidad

| Riesgo | Control |
|---|---|
| Opiniones anónimas o suplantadas | Solo con sesión; cada opinión muestra el nombre del restaurante autor. Una opinión por restaurante y proveedor (restricción única en la base). |
| Responsabilidad por lo publicado | Aviso visible en la lista, en cada proveedor y en el formulario: las opiniones son de cada restaurante y PlazaData no las verifica ni respalda. Normas de publicación junto al formulario. |
| Contenido ofensivo, falso o con datos personales | Reporte por motivo (lista cerrada), uno por restaurante; con 3 reportes se oculta automáticamente; el administrador revisa, oculta o restaura. El autor ve si su opinión está oculta. |
| XSS en comentarios | Se limpian caracteres de control e invisibles al recibirlos y el panel escapa todo al mostrarlo; la CSP no permite scripts en línea. |
| Abuso / spam | Límite de 30 escrituras por hora por IP en la comunidad, campos con longitud máxima y validación estricta (campos desconocidos rechazados). |
| CSRF | Igual que las cuentas: cabecera `X-PlazaData` obligatoria y cookie `SameSite=Lax`. |
| Caché de respuestas personalizadas | `/api/comunidad` y `/api/datos` se envían con `Cache-Control: no-store` y el service worker no las guarda. |
| Supresión de datos | Al eliminar una cuenta se borran sus opiniones y reportes; los proveedores que agregó quedan sin autor. |

## 3c. Recuperación de contraseña: decisiones de seguridad

| Riesgo | Control |
|---|---|
| Saber qué correos tienen cuenta | `POST /recuperar` responde siempre lo mismo (202) y el correo sale en un hilo aparte, así que la respuesta tarda igual. |
| Adivinar o robar el enlace | Token aleatorio de 256 bits; en la base solo su huella SHA-256; vence en 30 minutos; un solo uso; pedir uno nuevo anula el anterior. |
| Enlace con dominio falso (envenenamiento de la cabecera Host) | El enlace se arma con `URL_PUBLICA` (o `RENDER_EXTERNAL_URL`), nunca con la cabecera Host de la petición. |
| Token filtrado en logs o en el historial | Va después de `#` (el navegador no lo envía al servidor), la app lo borra de la barra de direcciones al leerlo, `Referrer-Policy: no-referrer`, y en producción nunca se registra. |
| Usar el mismo enlace dos veces a la vez | El enlace se marca como usado en el mismo `UPDATE` que lo valida (`usada_en IS NULL`); el cambio de clave y el cierre de sesiones van en una sola transacción. |
| Sesión robada que sigue viva | Al restablecer se cierran todas las sesiones de la cuenta. |
| Llenar el buzón de alguien o abusar del endpoint | 5 solicitudes cada 15 minutos por IP, máximo 3 correos por hora a una misma cuenta y 10 intentos de restablecer cada 15 minutos por IP. CSRF: cabecera `X-PlazaData`. |
| Enlace generado por el administrador | Solo con `X-Admin-Key`, respuesta `no-store`; se recomienda enviarlo únicamente por un canal confiable a la persona dueña de la cuenta. |

## 4. Lo que NO se implementó, y por qué

- **JWT.** Las sesiones son tokens opacos guardados (como huella) en la base: se pueden revocar al cerrar sesión, algo que un JWT
  no permite sin una lista de revocación.
- **Verificación del correo al registrarse.** El envío de correo ya existe para la recuperación, pero confirmar el correo al
  crear la cuenta se deja para cuando el SMTP esté configurado en producción.
- **Datos personales mínimos.** La cuenta solo pide correo, contraseña y, opcionalmente, el nombre del restaurante. Se pide la
  autorización de tratamiento de datos (Ley 1581 de 2012) y se ofrece eliminar la cuenta con todos sus datos.
- **Base de datos asíncrona.** Las rutas son funciones síncronas que FastAPI ejecuta en un grupo de hilos, así que no bloquean el
  bucle de eventos. Con el volumen de un piloto, un motor asíncrono añadiría complejidad sin beneficio medible.
- **Modelos ORM completos.** Se usa SQLAlchemy Core con consultas parametrizadas, que cumple el objetivo de evitar inyección.
- **Librerías de registro adicionales.** El registro en JSON se hace con la biblioteca estándar para no sumar dependencias.

## 5. Riesgos pendientes

1. **`PROXY_HOPS` en Render sin verificar.** Si el valor no coincide con los proxies reales, el límite de ritmo puede agrupar
   usuarios distintos o dejarse engañar. Verificación: abrir la app desde dos dispositivos y comprobar en los registros que el
   campo `ip` (una huella) es distinto en cada uno.
2. **El límite de ritmo está en memoria.** Con más de un proceso o tras un reinicio, el conteo se pierde. Suficiente para un piloto.
3. **Sin migraciones de esquema.** Las tablas se crean si faltan (así se añadieron las de cuentas). Para cambiar tablas existentes: Alembic.
4. **La tabla de eventos crece sin límite.** Definir un tiempo de retención antes de un uso amplio.
5. **Los comentarios pueden contener datos personales** si alguien los escribe. La pantalla lo desaconseja; revisar antes de compartirlos.
6. **Supuestos de datos:** la unidad de los huevos (por unidad) se infirió por la magnitud del precio.
7. **Bloqueo de ingreso por IP.** Varias personas detrás de la misma red (por ejemplo, el wifi de un restaurante) comparten el
   límite de 10 intentos fallidos. Suficiente para un piloto; a mayor escala, combinarlo con un límite por cuenta.
8. **Consulta al DANE en el plan gratuito de Render.** El servicio devuelve el histórico de todo el país y puede tardar minutos y
   usar bastante memoria. Verificar en los registros (`actualizacion_ok` / `actualizacion_error`) que termina bien en el plan
   elegido; si no, apagarla con `ACTUALIZAR_DANE=0` y actualizar con `python actualizar_sipsa.py` desde un equipo.
10. **TLS con el servidor del DANE desde Render.** Desde Render (EE. UU., OpenSSL 3) el DANE cortó el saludo TLS
   (`SSLEOFError`). La app reintenta con un contexto TLS compatible (TLS ≥ 1.2, `SECLEVEL=1`, renegociación legacy) que
   sigue verificando certificado y nombre. Si aun así falla, la causa probable es un bloqueo por IP: usar
   `ACTUALIZAR_DANE=0` en Render y actualizar desde un equipo en Colombia con `DATABASE_URL` apuntando a la base de Render.
9. **Moderación manual.** La comunidad depende de reportes y de que el administrador revise `/admin`. Con más uso, definir
   un tiempo de respuesta y términos de uso publicados.

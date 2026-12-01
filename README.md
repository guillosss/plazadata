# PlazaData MVP

Panel web para restaurantes con los precios del SIPSA-DANE de la **Central Mayorista** y la **Plaza Minorista «José María Villa»** de Medellín.
Fuente de los datos: DANE, SIPSA (información pública).

## Correr en tu computador
```
python -m pip install -r requirements.txt
python -m uvicorn api:app --reload
```
Abrir http://127.0.0.1:8000. Si la base está vacía, la aplicación carga sola `datos/sipsa_medellin.csv`.
Además, **cada vez que arranca consulta al DANE en segundo plano** y carga las semanas nuevas (ver «Actualización automática»).
Las tablas nuevas de cada versión se crean solas: no hace falta borrar `sipsa.db`.

## Pruebas
```
python -m pip install -r requirements-dev.txt
python -m pytest -q
```
172 pruebas: reglas de dominio, validación de entradas, ETL, API, cuentas de usuario, comunidad, informes, actualización automática y seguridad (inyección, límites, autenticación, cabeceras, aislamiento entre usuarios).

## Configuración (variables de entorno)
Copia `.env.example` como `.env` para desarrollo. Nunca subas `.env`.

| Variable | Para qué | Por defecto |
|---|---|---|
| `DATABASE_URL` | Base de datos | `sqlite:///sipsa.db` |
| `ADMIN_KEY` | Clave del resumen privado (mínimo 16 caracteres) | sin definir = desactivado |
| `ENTORNO` | `produccion` oculta `/docs` | `desarrollo` |
| `PROXY_HOPS` | Proxies de confianza delante de la app | `0` |
| `ALLOWED_HOSTS` | Dominios permitidos, separados por comas | cualquiera |
| `LOG_LEVEL` | Nivel de registro | `INFO` |
| `ACTUALIZAR_DANE` | Consultar el DANE al arrancar (`0` para apagarlo) | `1` |
| `RESPONSABLE` | Responsable de los datos (aparece en `/privacidad` y `/terminos`) | sin configurar |
| `CONTACTO_CORREO` | Correo de contacto para derechos de datos y reportes | sin configurar |
| `ACTUALIZAR_CADA_HORAS` | Repetir la consulta mientras la app siga encendida (`0` = solo al arrancar) | `24` |
| `URL_PUBLICA` | Dirección pública de la app, para los enlaces de recuperación (en Render se toma sola de `RENDER_EXTERNAL_URL`) | `http://127.0.0.1:8000` en desarrollo |
| `SMTP_HOST`, `SMTP_PUERTO` | Servidor de correo para enviar los enlaces de recuperación (587 = STARTTLS, 465 = TLS) | sin definir = sin correo |
| `SMTP_USUARIO`, `SMTP_CLAVE` | Credenciales del servidor de correo (secreto: solo en Render → Environment) | sin definir |
| `SMTP_REMITENTE` | Remitente, por ejemplo `PlazaData <no-responder@tudominio.co>` | sin definir |

Generar una clave: `python -c "import secrets; print(secrets.token_urlsafe(32))"`

## Cuentas de usuario (multiusuario)
La cuenta es opcional: sin cuenta, la app funciona como antes y guarda la canasta en el navegador.
Con cuenta (pestaña **Cuenta** → **Crear cuenta**), la canasta, las alertas y el mercado elegido se guardan en el servidor:
cada persona ve solo lo suyo y lo recupera al entrar desde otro dispositivo.

- Al crear la cuenta se sube la canasta que ya había en ese dispositivo.
- Al cerrar sesión se borran del dispositivo la canasta y las alertas (útil si varias personas usan el mismo celular o computador).
- **Eliminar mi cuenta** (pide la contraseña) borra del servidor la cuenta, la canasta y las alertas.

Rutas de la API (prefijo `/api/cuenta`): `POST /registro`, `POST /ingresar`, `POST /salir`, `GET /yo`,
`GET /preferencias`, `PUT /preferencias` y `POST /eliminar`. Las escrituras exigen la cabecera `X-PlazaData: 1`.
Las tablas nuevas (`usuario`, `sesion`, `canasta_item`, `alerta`) se crean solas al arrancar; no hace falta borrar `sipsa.db`.

Para editar el nombre del restaurante: `PUT /api/cuenta/perfil`.

### Datos de ejemplo (para presentar la comunidad en vivo)
`cargar_demo.py` crea 12 restaurantes, 20 proveedores y unas 100 opiniones. Los nombres y comentarios son realistas pero
**inventados** (no corresponden a negocios reales) y la app los identifica con la franja «Datos de ejemplo para la
presentación». Las cuentas usan correos `@demo.plazadata.test` (dominio reservado: nadie puede registrarlo desde la app).
La cuenta `demo1` trae canasta y alertas, y una opinión ofensiva queda oculta por reportes para mostrar la moderación.
Lo que publican estas cuentas **no cuenta en los informes**; en /admin aparece aparte como «Datos de ejemplo».
También simula el uso anónimo de 60 navegadores durante 8 semanas (identificadores `ejemplo-…`) y da canasta y alertas a
cada cuenta. En /admin, el interruptor **«Incluir datos de ejemplo»** los suma al informe y muestra una franja amarilla que
avisa que son simulados; los CSV descargados así terminan en `_DATOS_DE_EJEMPLO`. Apagado, el informe muestra solo lo real.

### Modelos de IA: pronóstico y variaciones inusuales
`entrenar_modelos.py` (o `entrenar_modelos_render.bat` en Windows) entrena, con los precios del DANE, una serie por producto y
mercado. Corre en tu computador y guarda los resultados en las tablas `modelo_precio` y `pronostico_precio`; Render solo los
lee, así que no consume memoria en el plan gratuito. `actualizar_render.bat` lo ejecuta solo después de cada actualización.

- **Pronóstico (4 semanas):** suavizamiento exponencial ETS (statsmodels) sobre el logaritmo del precio; para cada serie se
  elige automáticamente, por AICc, entre nivel simple y tendencia amortiguada. Rango probable del 80 %.
- **Precisión comprobada:** backtesting de las últimas 8 semanas frente al método ingenuo (repetir el último precio) y
  cobertura del rango. Resultado con los datos de 2026: error medio 4,4 % frente a 4,2 % del ingenuo (gana en 29 series,
  empata en 214, pierde en 90) y cobertura del 82 %. A una semana los precios mayoristas se comportan casi como una caminata
  aleatoria, así que la app muestra en cada producto si el modelo gana o no, sin exagerar la precisión.
- **Variaciones inusuales:** puntuación z robusta (mediana y MAD) del último cambio semanal frente a la historia del producto;
  se marca si |z| ≥ 3,5 y el cambio es de al menos 5 %. Aparece en el panel (⚡ inusual) y en /admin.

Instalación, solo la primera vez: `python -m pip install -r requirements-modelos.txt`.

### Inteligencia de mercado (/admin)
Sección con lo que la información acumulada permite decidir, todo agregado y anónimo (Ley 1581): hallazgos en lenguaje de
decisión, ranking de proveedores (promedio bayesiano y sellos Destacado / Recomendado / Regular / En observación), demanda
de productos (consultas, canastas y alertas), categorías demanda vs. oferta con la acción sugerida, proveedores por zona y
qué se busca en el Top 10. Cada tabla se descarga en CSV y el botón «Descargar todo el mercado» baja las cuatro.

- En Render, desde Windows: `cargar_demo_render.bat` (muestra la contraseña; cambia en cada carga y cada carga parte de cero).
- Para borrar todo después de la presentación: `cargar_demo_render.bat --borrar`.

### ¿Olvidaste tu contraseña?
En **Iniciar sesión** → **¿Olvidaste tu contraseña?** la persona escribe su correo y recibe un enlace para crear una
contraseña nueva. El enlace vence en 30 minutos, sirve una sola vez y, al usarlo, se cierran todas las sesiones de la cuenta.

- **Con correo configurado** (`SMTP_*`): el enlace llega solo al correo. Sirve cualquier proveedor SMTP (por ejemplo,
  una cuenta de Gmail con «contraseña de aplicación», Brevo o SendGrid).
- **Sin correo configurado** (hoy): en `/admin` → **Recuperar acceso**, escribe el correo de la cuenta, genera el enlace
  y envíaselo a la persona por un canal confiable (por ejemplo, WhatsApp a su número conocido).
- **En desarrollo**, sin SMTP, el enlace aparece en la consola (`recuperacion_enlace_desarrollo`). En producción nunca se registra.

Rutas: `POST /api/cuenta/recuperar` (siempre responde lo mismo, exista o no la cuenta), `POST /api/cuenta/restablecer`
y `POST /api/admin/enlace-recuperacion`.

## Top 10 de la semana
Pestaña **Top 10**: con los datos de la última semana publicada por el DANE muestra
- **Más económicos**: los 10 productos con menor precio promedio por kilo (aceites, por litro, y huevos, por unidad, no se incluyen porque no son comparables por kilo);
- **Más bajaron**: los 10 con mayor baja de precio frente a la semana anterior.
Se puede filtrar **por categoría** (verduras y hortalizas, frutas, papa-yuca-plátano, granos, carnes, pollo y huevos, pescados,
lácteos, despensa), cambiar de mercado y agregar cualquier producto a la canasta con «+».
Las categorías siguen los grupos del SIPSA y se asignan por reglas sobre el nombre del producto (`plazadata/domain.py`, `categoria_de`);
una prueba verifica que los 221 productos actuales tengan categoría.
API: `GET /api/precios/top?mercado=mayorista&criterio=economicos|bajaron&categoria=frutas` y `GET /api/precios/categorias`.

## Política de datos y términos
`/privacidad` (política de tratamiento de datos, Ley 1581 de 2012) y `/terminos` (términos de uso y normas de la comunidad).
El registro exige aceptarlos. Antes de abrir la app al público, define `RESPONSABLE` y `CONTACTO_CORREO`.

## Celular y computador
El diseño se adapta solo: en el celular, menú abajo y una columna; en el computador (pantallas de 900 px o más), menú lateral,
Top 10 en dos columnas y proveedores en cuadrícula.

## Comunidad de proveedores
Pestaña **Proveedores**: los restaurantes califican a sus proveedores con 1 a 5 estrellas y un comentario, y todos pueden leerlos.
- Leer es libre. Publicar exige cuenta **con el nombre del restaurante**, que aparece como autor de cada opinión.
- Cada restaurante tiene **una** opinión por proveedor; puede editarla o borrarla.
- Se muestra siempre el aviso: las opiniones son de cada restaurante, que responde por lo que publica; PlazaData no las verifica ni las respalda.
- No se duplican proveedores: «Doña Rosa S.A.S.» y «dona rosa sas» son el mismo.
- Cualquier restaurante puede **reportar** una opinión (ofensiva, falsa, con datos personales, spam). Con 3 reportes de restaurantes distintos se oculta
  hasta que el administrador la revise en `/admin` (ocultar o restaurar). Si el autor la edita, vuelve a publicarse.
- Al eliminar una cuenta se borran sus opiniones; los proveedores que agregó quedan para los demás.

API (prefijo `/api/comunidad`): `GET /opciones`, `GET /proveedores`, `POST /proveedores`, `GET /proveedores/{id}`,
`PUT /proveedores/{id}/mi-resena`, `DELETE /proveedores/{id}/mi-resena`, `POST /resenas/{id}/reportar`.

## Informes del emprendimiento
Abre `/admin` y escribe la clave. El informe incluye:
- **Resumen**: usuarios únicos, activos en 7 y 30 días, adherencia (activos 7 d / 30 d), aperturas, cuentas y opiniones.
- **Metas del piloto** con semáforo: cobertura de datos, restaurantes con cuenta, uso semanal, activación (canasta de 5 o más insumos), retención y opiniones.
- **Actividad por semana** (activos, nuevos, recurrentes, aperturas, cuentas y opiniones nuevas) con gráfica.
- **Retención por cohorte**: de quienes empezaron cada semana, cuántos vuelven en las semanas 1 a 4.
- **Frecuencia de uso** (días con uso en 30 días) y días promedio entre visitas.
- **Embudo de activación**: abrir → armar canasta → consultar a fondo → alertas → cuenta → comunidad.
- **Cuándo la usan**: por día de la semana y franja horaria.
- **Funciones más usadas** y **productos más consultados**.
- **Comunidad**: proveedores, opiniones, calificación promedio, mejor calificados y **moderación** de opiniones reportadas.
- **Datos del DANE**: última semana, registros, cobertura, historial de actualizaciones y botón para actualizar ahora.
- Cada tabla se descarga en **CSV** y el informe se puede **imprimir o guardar en PDF**.

La medición es anónima: un identificador aleatorio por navegador, sin nombre, correo ni IP. API: `GET /api/admin/informe`.

## Actualización automática desde el DANE
Cada vez que la aplicación arranca, consulta el servicio web oficial del DANE (SIPSA) **en segundo plano**:
la app responde de inmediato con los datos que ya tiene y, cuando el DANE contesta, carga las semanas nuevas
(la carga no duplica filas). Mientras siga encendida, repite la consulta cada 24 horas.
- Si el DANE no responde, la app sigue funcionando con los últimos datos y el error queda en el historial de `/admin`.
- El panel muestra hasta qué semana hay datos y si está «buscando datos nuevos del DANE…». Si llegan semanas nuevas mientras se usa, avisa.
- El estado está en `GET /api/datos/estado`. Desde `/admin` se puede lanzar una actualización manual.
- La consulta al DANE puede tardar varios minutos: el servicio devuelve el histórico de todo el país.

También se puede actualizar a mano: `python actualizar_sipsa.py` (queda registrado en el historial como «equipo»).

### En Render: actualizar desde un equipo en Colombia
El servidor del DANE corta las conexiones que llegan desde Render (verificado en nov-2026: `SSLEOFError` incluso con TLS
compatible), así que en Render `ACTUALIZAR_DANE=0` y los precios se cargan desde un computador en Colombia directo a la base de Render:
1. Copia la *External Database URL* de `plazadata-db` (Render → Connections) en `%USERPROFILE%\plazadata_render_url.txt`
   (una sola línea). Ese archivo queda **fuera** del proyecto: nunca lo subas a GitHub ni lo compartas.
2. Ejecuta `actualizar_render.bat` (doble clic). El resultado queda en `%USERPROFILE%\plazadata_actualizacion.log`.
3. Para hacerlo cada semana sin acordarte, prográmalo en el Programador de tareas de Windows.

## Publicar en Render
1. Subir el repositorio a GitHub (incluye `render.yaml`).
2. En render.com: **New → Blueprint** → elegir el repositorio → **Apply**.
3. La clave de administrador la genera Render: verla en el servicio → **Environment** → `ADMIN_KEY`.
4. Verificar `PROXY_HOPS` como indica `docs/ARQUITECTURA_Y_SEGURIDAD.md`.

El servicio gratuito se duerme tras 15 minutos sin uso y la base gratuita expira a los 30 días.

## Arquitectura y seguridad
Ver [`docs/ARQUITECTURA_Y_SEGURIDAD.md`](docs/ARQUITECTURA_Y_SEGURIDAD.md): capas, hallazgos de la revisión, correspondencia con OWASP Top 10, lo que no se implementó y los riesgos pendientes.

## Límites conocidos
- Sin cuenta, la canasta y las alertas se guardan solo en el navegador.
- Las opiniones de proveedores no se verifican; la moderación es por reportes y revisión manual.
- No hay recuperación de contraseña ni verificación del correo (requieren un servicio de envío de correo).
- Las alertas se muestran en el panel; el envío por correo no está implementado.
- La unidad de los huevos (por unidad) se infirió por la magnitud del precio; confirmar con el DANE.
- Entre mercados, algunos productos tienen presentaciones distintas: comparar con cautela.

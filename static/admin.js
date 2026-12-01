"use strict";
// Informes privados de PlazaData. La clave se envía en una cabecera (nunca en la URL) y solo vive en memoria.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));
const num = (v, dec = 0) => v === null || v === undefined ? "–" : Number(v).toLocaleString("es-CO", { maximumFractionDigits: dec });
const MENSAJES = { 401: "Clave incorrecta.", 429: "Demasiados intentos fallidos. Espera unos minutos.", 503: "El resumen está desactivado: falta definir ADMIN_KEY (16 caracteres o más) en el servidor." };
let CLAVE = null;
let CON_EJEMPLO = false;     // incluir los datos de ejemplo simulados (solo para presentar)
const TABLAS = {};          // datos de cada tabla, para exportarlos a CSV

async function pedir(ruta, metodo = "GET") {
  const r = await fetch(ruta, { method: metodo, headers: { "X-Admin-Key": CLAVE }, cache: "no-store" });
  if (!r.ok) throw Object.assign(new Error("HTTP " + r.status), { status: r.status });
  return r.status === 204 ? null : r.json();
}

async function enviar(ruta, cuerpo) {
  const r = await fetch(ruta, { method: "POST", headers: { "X-Admin-Key": CLAVE, "Content-Type": "application/json" },
    body: JSON.stringify(cuerpo), cache: "no-store" });
  let datos = null; try { datos = await r.json(); } catch (e) {}
  return { ok: r.ok, status: r.status, datos };
}

// ---------------------------------------------------------------- piezas
function tabla(id, cols, filas, opciones = {}) {
  TABLAS[id] = { cols, filas };
  const celda = (f, c) => { const v = typeof c[1] === "function" ? c[1](f) : f[c[1]]; return c[2] === "html" ? v : esc(v); };
  const visibles = opciones.mostrar ? filas.slice(0, opciones.mostrar) : filas;   // el CSV siempre lleva todas
  const cuerpo = filas.length ? visibles.map((f) => `<tr>${cols.map((c) => `<td>${celda(f, c)}</td>`).join("")}</tr>`).join("")
    : `<tr><td colspan="${cols.length}">Sin datos todavía</td></tr>`;
  return `<div class="tabla"><table><thead><tr>${cols.map((c) => `<th>${esc(c[0])}</th>`).join("")}</tr></thead><tbody>${cuerpo}</tbody></table>
    ${visibles.length < filas.length ? `<p class="sub">Se muestran ${visibles.length} de ${filas.length} filas; el CSV las trae todas.</p>` : ""}
    ${opciones.sinCsv ? "" : `<button class="csv" data-csv="${id}">Descargar CSV</button>`}</div>`;
}
function barras(filas, sufijo = "") {
  const max = Math.max(1, ...filas.map((f) => f.valor));
  return `<div class="barras">${filas.map((f) => `<div class="barra"><span class="et">${esc(f.etiqueta)}</span>
    <i><b data-w="${Math.round(f.valor / max * 100)}"></b></i><span class="v">${num(f.valor, 1)}${f.pct !== null && f.pct !== undefined ? ` · ${num(f.pct, 1)} %` : sufijo}</span></div>`).join("")}</div>`;
}
function graficaSemanas(semanas) {
  if (!semanas.length) return "";
  const W = 860, H = 180, L = 30, B = 26, T = 14, max = Math.max(1, ...semanas.map((s) => s.activos));
  const ancho = (W - L) / semanas.length;
  const cols = semanas.map((s, i) => {
    const h = (H - B - T) * s.activos / max, x = L + i * ancho + ancho * 0.15;
    return `<rect x="${x.toFixed(1)}" y="${(H - B - h).toFixed(1)}" width="${(ancho * 0.7).toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="#1f7a4d"><title>${esc(s.semana_desde)}: ${s.activos} activos</title></rect>
      ${semanas.length <= 16 || i % Math.ceil(semanas.length / 12) === 0 ? `<text x="${(x + ancho * 0.35).toFixed(1)}" y="${H - 8}" font-size="10" text-anchor="middle" fill="#6b7280">${esc(s.semana_desde.slice(5))}</text>` : ""}`;
  }).join("");
  return `<svg class="grafica" viewBox="0 0 ${W} ${H}" role="img" aria-label="Usuarios activos por semana">
    <text x="0" y="${T + 4}" font-size="10" fill="#6b7280">${max}</text><text x="0" y="${H - B}" font-size="10" fill="#6b7280">0</text>
    <line x1="${L}" x2="${W}" y1="${H - B}" y2="${H - B}" stroke="#e4e6ea"/>${cols}</svg>`;
}
const marca = (m) => m.cumple === null ? '<span class="sem gris">Sin datos</span>' : m.cumple ? '<span class="sem ok">Cumple</span>' : '<span class="sem no">No cumple</span>';
const celdaRet = (v) => v === null || v === undefined ? '<span class="tenue">–</span>' : `<span class="ret r${Math.min(4, Math.floor(v / 25))}">${num(v, 1)} %</span>`;

function descargarCsv(id) {
  const t = TABLAS[id]; if (!t) return;
  const limpio = (v) => String(v ?? "").replace(/<[^>]*>/g, "");
  const seguro = (v) => { let s = limpio(v); if (/^[=+\-@]/.test(s)) s = "'" + s; return '"' + s.replace(/"/g, '""') + '"'; };   // evita fórmulas en Excel
  const filas = [t.cols.map((c) => seguro(c[0])).join(";")]
    .concat(t.filas.map((f) => t.cols.map((c) => seguro(typeof c[1] === "function" ? (c[3] ? c[3](f) : c[1](f)) : f[c[1]])).join(";")));
  const blob = new Blob(["﻿" + filas.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `plazadata_${id}${CON_EJEMPLO ? "_DATOS_DE_EJEMPLO" : ""}.csv`;
  document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}

// ---------------------------------------------------------------- informe
function pintar(inf, res, reportadas) {
  const secciones = [["resumen", "Resumen"], ["metas", "Metas del piloto"], ["actividad", "Actividad"], ["retencion", "Retención"],
    ["frecuencia", "Frecuencia"], ["embudo", "Embudo"], ["horarios", "Horarios"], ["funciones", "Funciones y productos"],
    ["comunidad", "Comunidad"], ["mercado", "Inteligencia de mercado"], ["modelos", "Modelos de IA"], ["cuentas", "Recuperar acceso"], ["datos", "Datos del DANE"], ["comentarios", "Comentarios"]];
  $("#datos").innerHTML = `
    <div class="barra-sup"><span class="sub">Generado: ${esc(inf.generado_en)} (hora de Colombia)</span>
      <span><label class="interruptor"><input type="checkbox" id="conEjemplo" ${CON_EJEMPLO ? "checked" : ""}> Incluir datos de ejemplo</label>
        <button id="recargar" class="sec">Actualizar informe</button> <button id="imprimir" class="sec">Imprimir o guardar PDF</button></span></div>
    ${inf.con_ejemplo ? `<div class="aviso-ejemplo" role="note"><b>Datos de ejemplo simulados.</b> Este informe incluye uso, cuentas, canastas y opiniones
      generados con cargar_demo.py para la presentación: no son usuarios reales. Desactiva «Incluir datos de ejemplo» para ver solo los datos reales.</div>` : ""}
    <nav class="indice">${secciones.map(([k, t]) => `<a href="#s-${k}">${t}</a>`).join("")}</nav>

    <section id="s-resumen"><h2>Resumen</h2>
      <div class="tarjetas">${inf.kpis.map((k) => `<div class="t"><b>${num(k.valor, 1)}${k.detalle === "%" ? " %" : ""}</b><small>${esc(k.etiqueta)}</small>${k.detalle && k.detalle !== "%" ? `<em>${esc(k.detalle)}</em>` : ""}</div>`).join("")}</div></section>

    <section id="s-metas"><h2>Metas del piloto</h2><p class="sub">Indicadores con su meta (Anexos 7 y 8). Las marcadas como «propuesta» son metas sugeridas para esta etapa.</p>
      ${tabla("metas", [["Indicador", "indicador"], ["Valor", (m) => m.valor === null ? "–" : `${num(m.valor, 1)} ${m.unidad}`], ["Meta", (m) => `${num(m.meta)} ${m.unidad}`],
        ["Estado", marca, "html", (m) => m.cumple === null ? "Sin datos" : m.cumple ? "Cumple" : "No cumple"], ["Nota", "nota"]], inf.metas)}</section>

    <section id="s-actividad"><h2>Actividad por semana</h2><p class="sub">Usuarios activos = navegadores que usaron la app esa semana. Recurrentes = ya la habían usado antes.</p>
      ${graficaSemanas(inf.por_semana)}
      ${tabla("semanas", [["Semana desde (lunes)", "semana_desde"], ["Activos", "activos"], ["Nuevos", "nuevos"], ["Recurrentes", "recurrentes"],
        ["Aperturas", "aperturas"], ["Cuentas nuevas", "cuentas_nuevas"], ["Opiniones nuevas", "opiniones_nuevas"]], [...inf.por_semana].reverse())}</section>

    <section id="s-retencion"><h2>Retención por cohorte</h2><p class="sub">De quienes empezaron cada semana, qué porcentaje volvió en las semanas siguientes.</p>
      ${tabla("retencion", [["Empezaron la semana", "semana_desde"], ["Usuarios", "usuarios"],
        ...[0, 1, 2, 3].map((i) => [`Semana ${i + 1}`, (c) => celdaRet(c.retencion[i]), "html", (c) => c.retencion[i] ?? ""])], [...inf.retencion].reverse())}</section>

    <section id="s-frecuencia"><h2>Frecuencia de uso</h2><p class="sub">Días distintos con uso en los últimos 30 días, entre los usuarios activos de ese periodo.
      ${inf.dias_entre_visitas !== null ? `En promedio pasan <b>${num(inf.dias_entre_visitas, 1)} días</b> entre una visita y la siguiente.` : ""}</p>
      ${barras(inf.frecuencia)}</section>

    <section id="s-embudo"><h2>Embudo de activación</h2><p class="sub">Cuántos usuarios llegaron a cada paso (porcentaje sobre el total).</p>
      ${barras(inf.embudo)}</section>

    <section id="s-horarios"><h2>Cuándo la usan</h2><p class="sub">Aperturas de la app por día y por franja horaria (hora de Colombia).</p>
      <div class="dos"><div><h3>Por día</h3>${barras(inf.por_dia)}</div><div><h3>Por franja</h3>${barras(inf.por_franja)}</div></div></section>

    <section id="s-funciones"><h2>Funciones más usadas</h2>${barras(inf.funciones)}
      <h3>Productos más consultados</h3><p class="sub">Veces que se abrió su histórico o se agregó a una canasta.</p>${barras(inf.productos_consultados, " veces")}</section>

    <section id="s-comunidad"><h2>Comunidad de proveedores</h2>
      <div class="tarjetas">${inf.comunidad.map((k) => `<div class="t"><b>${num(k.valor, 2)}</b><small>${esc(k.etiqueta)}</small>${k.detalle ? `<em>${esc(k.detalle)}</em>` : ""}</div>`).join("")}</div>
      <h3>Mejor calificados</h3>${inf.mejores_proveedores.length ? barras(inf.mejores_proveedores, " ★") : '<p class="sub">Aún no hay opiniones.</p>'}
      <h3>Opiniones reportadas (moderación)</h3><p class="sub">Con 3 reportes de restaurantes distintos, una opinión se oculta sola. Revísalas aquí.</p>
      ${reportadas.length ? reportadas.map((r) => `<div class="com ${r.oculta ? "oculta" : ""}"><small>${esc(r.proveedor)} · ${esc(r.autor || "Restaurante")} · ${"★".repeat(r.estrellas)} ·
        ${r.reportes} reporte(s): ${esc(r.motivos.join(", "))} · ${r.oculta ? "OCULTA" : "visible"}</small>${esc(r.comentario || "(sin comentario)")}
        <div class="acc">${r.oculta ? `<button class="sec" data-mod="restaurar" data-id="${r.id}">Restaurar (revisada)</button>` : `<button class="sec" data-mod="ocultar" data-id="${r.id}">Ocultar</button>`}</div></div>`).join("")
        : '<p class="sub">No hay opiniones reportadas.</p>'}</section>

    <section id="s-mercado"><h2>Inteligencia de mercado</h2>
      <p class="sub">Lo que la información acumulada permite decidir: a qué proveedores destacar, qué productos pautar, dónde faltan proveedores y cuándo publicar.
        Todo es agregado y anónimo (Ley 1581 de 2012): no muestra correos ni permite saber quién consultó qué.</p>
      <h3>Hallazgos para decidir</h3>
      ${inf.mercado.hallazgos.length ? `<ol class="hallazgos">${inf.mercado.hallazgos.map((h) => `<li>${esc(h)}</li>`).join("")}</ol>` : '<p class="sub">Aún no hay datos suficientes.</p>'}
      <p><button id="csvMercado">Descargar todo el mercado (4 CSV)</button></p>

      <h3>Ranking de proveedores</h3>
      <p class="sub">Ordenado por puntaje bayesiano: el promedio se ajusta hacia 3,8★ cuando hay pocas opiniones, para no premiar a quien tiene solo una o dos.
        Sellos: <b>Destacado</b> (4,5★ o más con 5+ opiniones), <b>Recomendado</b> (4★ o más), <b>Regular</b>, <b>En observación</b> (menos de 3★), <b>Pocas opiniones</b> (menos de 3).</p>
      ${tabla("mejores_proveedores", [["#", "posicion"], ["Proveedor", "nombre"], ["Categoría", "categoria"], ["Zona", "zona"], ["Promedio ★", (f) => num(f.promedio, 2)],
        ["Opiniones", "opiniones"], ["Puntaje", (f) => num(f.puntaje, 2)], ["% 5★", (f) => num(f.pct_cinco, 1)], ["% 1–2★", (f) => num(f.pct_bajas, 1)],
        ["Sello", (f) => `<span class="sello s-${esc(f.sello.split(" ")[0].toLowerCase())}">${esc(f.sello)}</span>`, "html", (f) => f.sello],
        ["Ejemplo", (f) => f.ejemplo ? "Sí" : "No"]], inf.mercado.proveedores)}

      <h3>Demanda de productos</h3>
      <p class="sub">Interés = consultas del histórico + veces agregado + 2 × canastas que lo tienen + 3 × alertas activas (una alerta es la señal más fuerte de sensibilidad al precio).</p>
      ${tabla("demanda_productos", [["Producto", "producto"], ["Categoría", "categoria"], ["Consultas", "consultas"], ["Agregado", "agregados"],
        ["Canastas", "canastas"], ["Alertas", "alertas"], ["Interés", "interes"]], inf.mercado.demanda)}

      <h3>Categorías: demanda vs. oferta</h3>
      <p class="sub">Cruza el interés por cada grupo de alimentos con los proveedores de la comunidad. La última columna sugiere la acción.</p>
      ${tabla("categorias_oportunidad", [["Categoría", "categoria"], ["Interés", "interes"], ["% del interés", (f) => num(f.pct_interes, 1)], ["Vistas en Top 10", "vistas_top"],
        ["Proveedores", "proveedores"], ["Opiniones", "opiniones"], ["Promedio ★", (f) => num(f.promedio, 2)], ["Lectura", "lectura"]], inf.mercado.categorias)}

      <div class="dos"><div><h3>Proveedores por zona</h3>
        ${tabla("zonas", [["Zona", "zona"], ["Proveedores", "proveedores"], ["Opiniones", "opiniones"], ["Promedio ★", (f) => num(f.promedio, 2)]], inf.mercado.zonas)}</div>
        <div><h3>Qué buscan en el Top 10</h3>${inf.mercado.criterios_top.length ? barras(inf.mercado.criterios_top) : '<p class="sub">Sin consultas todavía.</p>'}</div></div>
    </section>

    <section id="s-modelos"><h2>Modelos de IA: pronóstico y variaciones inusuales</h2>
      ${!inf.modelos.entrenado ? '<p class="sub">Aún no se han entrenado. Ejecuta <b>entrenar_modelos.py</b> (o actualizar_render.bat) en tu computador.</p>' : `
      <p class="sub">Entrenados el ${esc(inf.modelos.generado_en)} con datos del DANE hasta el ${esc(inf.modelos.fecha_dato)}. Usan solo precios oficiales (no datos de ejemplo).
        <b>Pronóstico:</b> suavizamiento exponencial (ETS, statsmodels) con selección automática del modelo por AICc.
        <b>Variaciones inusuales:</b> puntuación z robusta (mediana y MAD) de la variación semanal frente a la historia de cada producto.</p>
      <div class="tarjetas">
        ${[["Series analizadas", inf.modelos.series], ["Con pronóstico", inf.modelos.con_pronostico],
           ["Error medio del modelo", num(inf.modelos.error_modelo, 2) + " %"], ["Error del método ingenuo", num(inf.modelos.error_ingenuo, 2) + " %"],
           ["Cobertura del rango 80 %", num(inf.modelos.cobertura, 1) + " %"], ["Inusuales esta semana", inf.modelos.inusuales.length]]
          .map(([e, v]) => `<div class="t"><b>${esc(String(v))}</b><small>${esc(e)}</small></div>`).join("")}
      </div>
      <p>Frente al método ingenuo («la próxima semana cuesta lo mismo que esta»), el modelo <b>gana en ${inf.modelos.gana}</b>, <b>empata en ${inf.modelos.empata}</b>
        y <b>pierde en ${inf.modelos.pierde}</b> series (backtesting de 8 semanas a una semana). Lectura honesta: a una semana los precios mayoristas se comportan
        casi como una caminata aleatoria; el aporte principal es el <b>rango probable</b>, que acierta en el ${num(inf.modelos.cobertura, 1)} % de las semanas, y la detección de anomalías.</p>

      <h3>Variaciones inusuales de la última semana</h3>
      <p class="sub">Candidatas a alerta para los usuarios y a contenido: el cambio es atípico para ese producto (|z| ≥ 3,5 y al menos 5 %).</p>
      ${tabla("variaciones_inusuales", [["Producto", "producto"], ["Mercado", "mercado"], ["Cambio semanal %", (f) => num(f.cambio_ultimo, 1)],
        ["Lo normal ± %", (f) => num(f.cambio_tipico, 1)], ["z robusta", (f) => num(f.z, 1)]], inf.modelos.inusuales)}

      <div class="dos"><div><h3>Productos más volátiles</h3>
        ${tabla("productos_volatiles", [["Producto", "producto"], ["Mercado", "mercado"], ["Cambio típico ± %", (f) => num(f.cambio_tipico, 1)]], inf.modelos.volatiles)}</div>
        <div><h3>Cómo leer el pronóstico</h3><p class="sub">Cada serie se prueba pronosticando sus últimas 8 semanas como si no se conocieran.
          «Gana» si su error es al menos 0,1 puntos menor que el del método ingenuo. La app le muestra al usuario ese veredicto, sin exagerar la precisión.</p></div></div>

      <h3>Precisión por producto</h3>
      <p class="sub">Ordenada de donde más gana el modelo a donde más pierde.</p>
      ${tabla("precision_modelos", [["Producto", "producto"], ["Mercado", "mercado"], ["Modelo", "modelo"], ["Error modelo %", (f) => num(f.error_modelo, 2)],
        ["Error ingenuo %", (f) => num(f.error_ingenuo, 2)], ["Cobertura %", (f) => num(f.cobertura, 1)], ["Veredicto", "veredicto"],
        ["Pronóstico próx. semana", (f) => num(f.pronostico, 0)], ["Rango inferior", (f) => num(f.inferior, 0)], ["Rango superior", (f) => num(f.superior, 0)]], inf.modelos.precision, { mostrar: 15 })}`}
    </section>

    <section id="s-cuentas"><h2>Recuperar acceso de un usuario</h2>
      <p class="sub">Si un restaurante olvidó su contraseña y no le llega el correo, genera aquí su enlace. Vence en 30 minutos y sirve una sola vez.
        Envíaselo solo a la persona dueña de la cuenta (por ejemplo, por WhatsApp a su número conocido); quien tenga el enlace puede cambiar la contraseña.</p>
      <p><input id="recCorreo" type="email" maxlength="254" placeholder="correo@restaurante.com" autocomplete="off">
        <button id="recGenerar">Generar enlace</button></p>
      <p id="recMsg" class="sub" role="status"></p>
      <p id="recSalida" hidden><input id="recEnlace" readonly> <button id="recCopiar" class="sec">Copiar</button></p></section>

    <section id="s-datos"><h2>Datos del DANE</h2>
      <div class="tarjetas">${inf.datos.map((k) => `<div class="t"><b>${k.valor === null ? esc(k.detalle) : num(k.valor, 1) + (k.detalle === "%" ? " %" : "")}</b><small>${esc(k.etiqueta)}</small>${k.valor !== null && k.detalle && k.detalle !== "%" ? `<em>${esc(k.detalle)}</em>` : ""}</div>`).join("")}</div>
      <p><button id="actualizarDane">Traer ahora los últimos datos del DANE</button> <span id="msgDane" class="sub"></span></p>
      <h3>Historial de actualizaciones</h3>
      ${tabla("actualizaciones", [["Inicio", "iniciada_en"], ["Origen", "origen"], ["Estado", "estado"], ["Filas", "filas"], ["Última semana", "ultima_fecha"],
        ["Semanas nuevas", "semanas_nuevas"], ["Mensaje", "mensaje"]], inf.actualizaciones)}</section>

    <section id="s-comentarios"><h2>Comentarios de los usuarios</h2>
      ${res.comentarios.length ? res.comentarios.map((c) => `<div class="com"><small>${esc(c.fecha)} · ${esc(c.pantalla || "")}</small>${esc(c.texto)}</div>`).join("") : '<p class="sub">Sin comentarios todavía.</p>'}
      <h3>Por usuario (código aleatorio)</h3>
      ${tabla("usuarios", [["Código", "cliente"], ["Primer uso", "primer_uso"], ["Último uso", "ultimo_uso"], ["Días activos", "dias_activos"], ["Semanas activas", "semanas_activas"], ["Eventos", "eventos"]], res.por_usuario)}
    </section>
    <p class="sub">${esc(inf.nota)}</p>`;

  document.querySelectorAll("[data-w]").forEach((b) => { b.style.width = b.dataset.w + "%"; });     // sin estilos en línea (CSP)
  document.querySelectorAll("[data-csv]").forEach((b) => b.addEventListener("click", () => descargarCsv(b.dataset.csv)));
  $("#recargar").addEventListener("click", cargarTodo);
  $("#conEjemplo").addEventListener("change", (e) => { CON_EJEMPLO = e.target.checked; cargarTodo(); });
  $("#csvMercado").addEventListener("click", () => {
    ["mejores_proveedores", "demanda_productos", "categorias_oportunidad", "zonas"].forEach((id, i) => setTimeout(() => descargarCsv(id), i * 400));
  });
  $("#imprimir").addEventListener("click", () => window.print());
  $("#actualizarDane").addEventListener("click", async () => {
    try { const r = await pedir("/api/admin/actualizar", "POST"); $("#msgDane").textContent = r.mensaje + " Puede tardar varios minutos; luego pulsa «Actualizar informe»."; }
    catch (e) { $("#msgDane").textContent = "No se pudo iniciar."; }
  });
  $("#recGenerar").addEventListener("click", async () => {
    const correo = $("#recCorreo").value.trim(), msg = $("#recMsg");
    $("#recSalida").hidden = true; msg.textContent = "";
    if (!correo) { msg.textContent = "Escribe el correo de la cuenta."; return; }
    let r = null; try { r = await enviar("/api/admin/enlace-recuperacion", { correo }); } catch (e) {}
    if (!r) { msg.textContent = "Sin conexión."; return; }
    if (!r.ok) { msg.textContent = r.status === 404 ? "No hay una cuenta con ese correo." : r.status === 422 ? "Escribe un correo válido." : (MENSAJES[r.status] || (r.datos && r.datos.detail) || "No se pudo generar."); return; }
    $("#recEnlace").value = r.datos.enlace; $("#recSalida").hidden = false;
    msg.textContent = `Enlace para ${r.datos.correo}. Vence: ${r.datos.vence_en}.`;
  });
  $("#recCopiar").addEventListener("click", async () => {
    const campo = $("#recEnlace");
    try { await navigator.clipboard.writeText(campo.value); $("#recMsg").textContent = "Enlace copiado."; }
    catch (e) { campo.select(); }
  });
  document.querySelectorAll("[data-mod]").forEach((b) => b.addEventListener("click", async () => {
    try { await pedir(`/api/admin/opiniones/${b.dataset.id}/${b.dataset.mod}`, "POST"); cargarTodo(); } catch (e) { alert("No se pudo aplicar."); }
  }));
}

async function cargarTodo() {
  try {
    const [inf, res, rep] = await Promise.all([pedir("/api/admin/informe" + (CON_EJEMPLO ? "?ejemplo=true" : "")), pedir("/api/admin/resumen" + (CON_EJEMPLO ? "?ejemplo=true" : "")), pedir("/api/admin/opiniones-reportadas")]);
    $("#acceso").hidden = true; $("#datos").hidden = false;
    pintar(inf, res, rep);
  } catch (e) {
    CLAVE = null; $("#acceso").hidden = false; $("#datos").hidden = true;
    $("#error").textContent = e.status ? (MENSAJES[e.status] || "No se pudo cargar (" + e.status + ").") : "No hay conexión con el servidor.";
  }
}

function entrar() {
  const clave = $("#clave").value;
  $("#error").textContent = "";
  if (!clave) { $("#error").textContent = "Escribe la clave."; return; }
  CLAVE = clave; $("#clave").value = "";
  cargarTodo();
}

// ---------------------------------------------------------------- mostrar u ocultar la contraseña (botón con ojo)
const OJO_ABIERTO = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="2"/></svg>';
const OJO_TACHADO = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="2"/><path d="M3 3l18 18" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
function agregarOjos(raiz = document) {
  raiz.querySelectorAll('input[type="password"]:not([data-ojo])').forEach((input) => {
    input.dataset.ojo = "1";
    const caja = document.createElement("span"); caja.className = "con-ojo";
    input.parentNode.insertBefore(caja, input); caja.appendChild(input);
    const boton = document.createElement("button"); boton.type = "button"; boton.className = "ojo";
    const pintar = () => {
      const visible = input.type === "text", texto = visible ? "Ocultar contraseña" : "Mostrar contraseña";
      boton.innerHTML = visible ? OJO_TACHADO : OJO_ABIERTO;
      boton.setAttribute("aria-label", texto); boton.setAttribute("aria-pressed", String(visible)); boton.title = texto;
    };
    boton.addEventListener("click", () => { input.type = input.type === "password" ? "text" : "password"; pintar(); input.focus(); });
        pintar(); caja.appendChild(boton);
  });
}
agregarOjos();
$("#ver").addEventListener("click", () => { const c = $("#clave"); if (c) c.type = "password"; entrar(); });
$("#clave").addEventListener("keydown", (e) => { if (e.key === "Enter") entrar(); });

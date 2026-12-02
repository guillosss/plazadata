"use strict";
// Lógica del panel de PlazaData (archivo aparte: la CSP no permite scripts en línea).
// ---------------------------------------------------------------- utilidades
const SUGERIDOS = [
  ["Verduras y hortalizas", ["Papa capira", "Papa criolla limpia", "Tomate chonto regional", "Cebolla cabezona blanca", "Cebolla junca", "Zanahoria larga vida", "Pimentón", "Ajo", "Cilantro", "Lechuga Batavia"]],
  ["Frutas y plátano", ["Aguacate Hass", "Limón Tahití", "Limón común", "Plátano hartón verde", "Banano criollo", "Naranja Valencia"]],
  ["Granos y despensa", ["Arroz de primera", "Fríjol cargamanto rojo", "Lenteja importada", "Aceite girasol", "Azúcar morena"]],
  ["Carnes, pollo, pescado y huevos", ["Carne de res, sobrebarriga", "Carne de res, costilla", "Carne de cerdo, costilla", "Pechuga de pollo", "Pollo entero congelado sin vísceras", "Tilapia roja entera congelada", "Huevo rojo A"]],
];
const ETIQUETA = { mayorista: "Central Mayorista", minorista: "Plaza Minorista" };
const $ = (s) => document.querySelector(s);
const cop = (n) => "$ " + Math.round(n).toLocaleString("es-CO");
const pct = (n) => n.toLocaleString("es-CO", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + "%";
const fechaCorta = (iso) => { const [y, m, d] = iso.split("-"); return `${d}/${m}/${y}`; };
const mesCorto = (iso) => { const [, m, d] = iso.split("-"); return `${parseInt(d)} ${["ene","feb","mar","abr","may","jun","jul","ago","sep","oct","nov","dic"][parseInt(m) - 1]}`; };
// Ilustraciones propias (SVG en /static/img): íconos por categoría de alimento y encabezados de cada sección.
const CAT_VALIDA = /^[a-z_]{2,20}$/;
const icoCat = (c, cls = "ico-cat") => `<img class="${cls}" src="/static/img/cat/${CAT_VALIDA.test(c || "") ? c : "otros"}.svg" alt="" width="28" height="28">`;
const hero = (titulo, sub, img, extra = "") => `<section class="hero"><div class="hero-txt"><h1>${titulo}</h1>${sub ? `<p>${sub}</p>` : ""}${extra}</div>
  <img class="hero-img" src="/static/img/${img}.svg" alt="" width="160" height="110"></section>`;
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));
// Si hay sesión iniciada, cada cambio de canasta, alertas o mercado también se guarda en la cuenta (ver «cuenta»).
const guardar = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} if (CLAVES_CUENTA.includes(k)) programarSync(); };
const leer = (k, def) => { try { const v = JSON.parse(localStorage.getItem(k)); return v ?? def; } catch (e) { return def; } };
// Lo guardado en el navegador se trata como entrada no confiable: se valida tipo, tamaño y rango antes de usarlo.
const esTextoCorto = (v) => typeof v === "string" && v.length > 0 && v.length <= 200;
const leerCanasta = () => { const v = leer("pd_canasta", null); return Array.isArray(v) ? [...new Set(v.filter(esTextoCorto))].slice(0, 40) : null; };
const umbralValido = (v) => { const n = Number(v); return Number.isFinite(n) ? Math.min(100, Math.max(0.5, n)) : 5; };
const leerAlertas = () => {
  const v = leer("pd_alertas", {}), limpio = {};
  if (v && typeof v === "object" && !Array.isArray(v)) Object.keys(v).slice(0, 60).forEach((k) => {
    if (esTextoCorto(k) && v[k] && typeof v[k] === "object") limpio[k] = { umbral: umbralValido(v[k].umbral), activa: v[k].activa === true };
  });
  return limpio;
};
const leerCliente = () => { const v = leer("pd_cliente", null); return (typeof v === "string" && /^[A-Za-z0-9-]{8,64}$/.test(v)) ? v : null; };
const leerMercado = () => { const v = leer("pd_mercado", "mayorista"); return (typeof v === "string" && /^[a-z]{1,20}$/.test(v)) ? v : "mayorista"; };
const nuevoId = () => (self.crypto && crypto.randomUUID) ? crypto.randomUUID() : (Date.now().toString(36) + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2));

// ---------------------------------------------------------------- estado (en este navegador y, con sesión, también en la cuenta)
const CLAVES_CUENTA = ["pd_canasta", "pd_alertas", "pd_mercado"];
const estado = {
  vista: "panel",
  usuario: null,                   // perfil de la cuenta si hay sesión iniciada; null = uso sin cuenta
  mercado: leerMercado(),
  mercados: [],
  canasta: leerCanasta(),          // null = primera vez → se guía la elección de insumos
  alertas: leerAlertas(),            // { producto: { umbral: 5, activa: true } }
  cliente: leerCliente() || (() => { const id = nuevoId(); guardar("pd_cliente", id); return id; })(),
  producto: null, semanas: 12, precios: [], borrador: new Set(), sinConexion: false,
  datos: null, avisoDatos: null, topCriterio: "economicos", topCategoria: "", categorias: null,
  opciones: null, proveedorId: null, filtroProv: { q: "", categoria: "", orden: "mejor" },
};
estado.producto = (estado.canasta && estado.canasta[0]) || null;

// Medición de uso anónima: solo eventos de una lista cerrada, con un identificador aleatorio.
function registrar(evento, detalle) {
  try {
    fetch("/api/evento", { method: "POST", headers: { "Content-Type": "application/json" }, keepalive: true,
      body: JSON.stringify({ cliente: estado.cliente, evento, detalle: detalle ? String(detalle).slice(0, 200) : null }) }).catch(() => {});
  } catch (e) {}
}

async function api(ruta) {
  const r = await fetch(ruta);
  // Sin conexión si el service worker entregó una copia guardada o si el dispositivo informa que no hay red.
  estado.sinConexion = r.headers.get("X-Desde-Cache") === "1" || navigator.onLine === false;
  if (!r.ok) throw new Error("Error " + r.status);
  return r.json();
}
const bannerConexion = () => estado.sinConexion ? '<div class="aviso ambar">Sin conexión: se muestran los últimos datos guardados en este dispositivo.</div>' : "";

function tendencia(p) {
  if (p.variacion_pct === null || p.variacion_pct === undefined) return '<span class="igual">–</span>';
  const v = p.variacion_pct;
  const ia = p.inusual ? '<span class="inusual" title="Variación inusual para este producto">⚡ inusual</span>' : "";
  if (v > 0) return `<span class="sube">↑ ${pct(v)}</span>${ia}`;
  if (v < 0) return `<span class="baja">↓ ${pct(Math.abs(v))}</span>${ia}`;
  return `<span class="igual">→ ${pct(0)}</span>`;
}
// Detección de anomalías (modelo de IA): la variación es atípica frente a la historia de ESE producto.
const avisoInusual = (p) => `<div class="aviso inusual-aviso"><b>⚡ Variación inusual:</b> ${esc(p.producto)} ${p.variacion_pct > 0 ? "subió" : "bajó"} ${pct(Math.abs(p.variacion_pct))} esta semana;
  mucho más de lo normal (suele moverse ±${pct(p.variacion_tipica)}).</div>`;
function alertasActivas() {
  return estado.precios.filter((p) => {
    const a = estado.alertas[p.producto];
    return p.disponible && !p.desactualizado && a && a.activa && a.umbral > 0 && p.variacion_pct !== null && Math.abs(p.variacion_pct) > a.umbral;
  });
}
function selectorMercado() {
  if (estado.mercados.length < 2) return "";
  return '<div class="seg" role="group" aria-label="Mercado">' + estado.mercados.map((m) =>
    `<button class="chip ${estado.mercado === m.clave ? "act" : ""}" data-mercado="${m.clave}">${esc(m.etiqueta)}</button>`).join("") + "</div>";
}
function ligarSelectorMercado(despues) {
  document.querySelectorAll("[data-mercado]").forEach((b) => b.addEventListener("click", () => {
    if (estado.mercado === b.dataset.mercado) return;
    estado.mercado = b.dataset.mercado; guardar("pd_mercado", estado.mercado); registrar("cambiar_mercado", estado.mercado); despues();
  }));
}
const etiquetaMercado = () => ETIQUETA[estado.mercado] || estado.mercado;

async function cargarPrecios() {
  if (!estado.canasta || !estado.canasta.length) { estado.precios = []; return; }
  const qs = estado.canasta.map((p) => "producto=" + encodeURIComponent(p)).join("&");
  estado.precios = await api(`/api/precios/ultimo?${qs}&mercado=${encodeURIComponent(estado.mercado)}`);
}

// ---------------------------------------------------------------- vista: canasta (primer uso y edición)
function vistaCanasta() {
  const inicio = estado.canasta === null;
  const sugeridos = new Set(SUGERIDOS.flatMap((g) => g[1]));
  const extras = () => [...estado.borrador].filter((n) => !sugeridos.has(n));
  const chip = (n) => `<button class="opcion ${estado.borrador.has(n) ? "sel" : ""}" data-n="${esc(n)}">${esc(n)}</button>`;
  let h = `<h1>${inicio ? "Arma tu canasta" : "Mi canasta"}</h1>
    <p class="sub">Elige los insumos que más compras${inicio ? " (con 5 o más verás mejor tus precios)" : ""}. Podrás cambiarlos cuando quieras.</p>`;
  const ICO_GRUPO = ["verduras", "frutas", "granos", "carnes"];
  SUGERIDOS.forEach(([g, items], k) => { h += `<h2 class="con-ico">${icoCat(ICO_GRUPO[k], "ico-cat chico")}${esc(g)}</h2><div class="grupo">${items.map(chip).join("")}</div>`; });
  h += `<div id="extras"></div>
    <h2>¿No ves tu insumo?</h2>
    <input class="campo" id="buscar" list="opciones" placeholder="Escribe para buscar (ej. zanahoria, panela)" autocomplete="off" aria-label="Buscar insumo">
    <datalist id="opciones"></datalist>
    <button class="btn suave" id="btnAgregar">+ Agregar a mi canasta</button>
    <button class="btn" id="btnListo"></button>
    ${inicio ? "" : '<button class="btn suave" id="btnVolver">Volver</button>'}
    ${inicio && !estado.usuario ? '<button class="enlace" id="btnYaTengo">¿Ya tienes cuenta? Inicia sesión</button>' : ""}
    <p class="pie">Los precios son de la Central Mayorista y la Plaza Minorista de Medellín (DANE-SIPSA). ${estado.usuario ? "Tu canasta se guarda en tu cuenta." : "Tu canasta se guarda solo en este dispositivo."}</p>`;
  $("#contenido").innerHTML = h;

  const pintarExtras = () => {
    const ex = extras();
    $("#extras").innerHTML = ex.length ? `<h2>Otros insumos que elegiste</h2><div class="grupo">${ex.map(chip).join("")}</div>` : "";
    ligarChips();
  };
  const actualizarBoton = () => { const n = estado.borrador.size; const b = $("#btnListo"); b.disabled = n === 0; b.textContent = n === 0 ? "Elige al menos un insumo" : `Ver mis precios (${n})`; };
  function ligarChips() {
    document.querySelectorAll(".opcion").forEach((b) => { b.onclick = () => {
      const n = b.dataset.n;
      if (estado.borrador.has(n)) estado.borrador.delete(n); else estado.borrador.add(n);
      b.classList.toggle("sel", estado.borrador.has(n)); actualizarBoton();
      if (!sugeridos.has(n)) pintarExtras();
    }; });
  }
  pintarExtras(); actualizarBoton();

  $("#buscar").addEventListener("input", async (e) => {
    const q = e.target.value.trim(); if (q.length < 2) return;
    try { const lista = await api("/api/productos?q=" + encodeURIComponent(q)); $("#opciones").innerHTML = lista.map((o) => `<option value="${esc(o)}">`).join(""); } catch (err) {}
  });
  $("#btnAgregar").addEventListener("click", async () => {
    const v = $("#buscar").value.trim(); if (!v) return;
    let lista = []; try { lista = await api("/api/productos?q=" + encodeURIComponent(v) + "&limite=60"); } catch (err) {}
    const exacto = lista.find((o) => o.toLowerCase() === v.toLowerCase());
    if (!exacto) { alert("Elige un producto de la lista que aparece al escribir."); return; }
    estado.borrador.add(exacto); $("#buscar").value = ""; actualizarBoton();
    document.querySelectorAll(".opcion").forEach((b) => { if (b.dataset.n === exacto) b.classList.add("sel"); });
    if (!sugeridos.has(exacto)) pintarExtras();
  });
  $("#btnListo").addEventListener("click", async () => {
    const nueva = [...estado.borrador], antes = estado.canasta || [];
    if (inicio) registrar("completar_canasta", nueva.length);
    else {
      nueva.filter((n) => !antes.includes(n)).forEach((n) => registrar("agregar_insumo", n));
      antes.filter((n) => !nueva.includes(n)).forEach((n) => registrar("quitar_insumo", n));
    }
    estado.canasta = nueva; guardar("pd_canasta", nueva);
    if (!nueva.includes(estado.producto)) estado.producto = nueva[0];
    ir("panel");
  });
  if (!inicio) $("#btnVolver").addEventListener("click", () => ir("panel"));
  const ya = $("#btnYaTengo"); if (ya) ya.addEventListener("click", () => { modoCuenta = "ingresar"; ir("cuenta"); });
}

// ---------------------------------------------------------------- vista: panel
function vistaPanel() {
  const ok = estado.precios.filter((p) => p.disponible && !p.desactualizado);
  const semana = ok.length ? fechaCorta(ok[0].fecha) : "";
  const suben = ok.filter((p) => p.variacion_pct > 0).length, bajan = ok.filter((p) => p.variacion_pct < 0).length;
  const resumen = ok.length ? `<div class="hero-chips"><span>▲ ${suben} ${suben === 1 ? "sube" : "suben"}</span><span>▼ ${bajan} ${bajan === 1 ? "baja" : "bajan"}</span><span>${ok.length} con precio</span></div>` : "";
  let h = bannerConexion() + hero(`Precios de ${esc(etiquetaMercado())}`, `Datos oficiales DANE-SIPSA · Medellín${semana ? "<br>Semana que termina el " + semana : ""}`, "plaza", resumen)
    + `${selectorMercado()}
    <p class="sub">La tendencia compara el precio promedio con el de la semana anterior.</p>`;
  alertasActivas().forEach((p) => {
    h += `<div class="aviso alerta">Alerta: ${esc(p.producto)} varió ${pct(p.variacion_pct)} (tu umbral: ${umbralValido(estado.alertas[p.producto].umbral)}%)</div>`;
  });
  ok.filter((p) => p.inusual && p.variacion_tipica !== null && p.variacion_tipica !== undefined).forEach((p) => { h += avisoInusual(p); });
  h += '<table><thead><tr><th>Insumo</th><th class="num">Mín.</th><th class="num">Máx.</th><th class="num">Tendencia</th></tr></thead><tbody>';
  estado.precios.forEach((p) => {
    const unidad = p.unidad_codigo !== "kg" ? `<span class="viejo">${esc(p.unidad)}</span>` : "";
    const nombre = (extra) => `<td class="nombre"><span class="con-ico">${icoCat(p.categoria)}<span>${esc(p.producto)}${unidad}${extra}</span></span></td>`;
    if (!p.disponible) { h += `<tr>${nombre("")}<td colspan="3" class="igual">Sin datos en ${esc(etiquetaMercado())}</td></tr>`; return; }
    const viejo = p.desactualizado ? `<span class="viejo">último dato: ${mesCorto(p.fecha)}</span>` : "";
    h += `<tr class="fila" data-producto="${esc(p.producto)}">${nombre(viejo)}
      <td class="num">${cop(p.minimo)}</td><td class="num">${cop(p.maximo)}</td><td class="num">${p.desactualizado ? '<span class="igual">–</span>' : tendencia(p)}</td></tr>`;
  });
  h += `</tbody></table>
    <p class="pie">Precios en COP/kg, salvo donde se indica otra unidad. Toca un insumo para ver su histórico y compararlo entre mercados.</p>
    <button class="btn borde" id="btnEditar">Editar mi canasta</button>
    <button class="enlace" id="btnComentar">¿Qué le falta a esta herramienta? Cuéntanos</button>
    <p class="pie">Medimos de forma anónima cómo se usa la aplicación para mejorarla. No guardamos tu nombre ni datos personales.
      <a href="/privacidad">Privacidad</a> · <a href="/terminos">Términos</a></p>${lineaDatos()}`;
  $("#contenido").innerHTML = h;
  ligarSelectorMercado(async () => { await cargarPrecios(); vistaPanel(); });
  document.querySelectorAll("tr.fila").forEach((tr) => tr.addEventListener("click", () => { estado.producto = tr.dataset.producto; ir("hist"); }));
  $("#btnEditar").addEventListener("click", () => ir("canasta"));
  $("#btnComentar").addEventListener("click", () => abrirComentario("panel"));
}

// ---------------------------------------------------------------- pronóstico (modelo de IA) en el histórico
function tarjetaPronostico(pron, ult) {
  if (!pron) return "";
  const q = pron.puntos[0];
  const cien = (v) => cop(Math.round(v / 100) * 100);          // sin falsa precisión: a la centena
  const cambio = (q.precio - ult.promedio) / ult.promedio * 100;
  const tendencia = Math.abs(cambio) < 1 ? "Estable" : cambio > 0 ? "Podría subir" : "Podría bajar";
  const cob = pron.cobertura || 0;
  // confianza: qué tan seguido el precio real cayó en el rango; si el modelo pierde contra el método simple, no pasa de media
  const [conf, claseConf] = cob >= 75 && pron.veredicto !== "pierde" ? ["alta", "alta"] : cob >= 50 ? ["media", "media"] : ["baja", "baja"];
  const precision = { gana: "En este producto el modelo acierta más que repetir el último precio.",
    empata: "En este producto el modelo acierta igual que repetir el último precio.",
    pierde: "En este producto el modelo no acierta más que repetir el último precio." }[pron.veredicto] || "";
  return `<div class="card pronostico">
    <div class="pron-tit">✦ Próxima semana · estimado con IA</div>
    <div class="pron-precio">≈ ${cien(q.precio)} <span class="pron-tend">${tendencia}</span></div>
    <p>Probablemente entre <b>${cien(q.inferior)}</b> y <b>${cien(q.superior)}</b>.</p>
    <p class="pron-conf conf-${claseConf}">Confianza ${conf}</p>
    <details class="pron-det"><summary>¿Cómo se calcula?</summary>
      <p>Un modelo de inteligencia artificial (${esc(pron.modelo)}) aprende de la historia de precios del DANE.
        Lo probamos con las últimas ${pron.pruebas} semanas: el precio real cayó dentro del rango ${Math.round(cob * pron.pruebas / 100)} de ${pron.pruebas} veces.
        ${precision} Error promedio: ${pct(pron.error_modelo)} (repetir el último precio: ${pct(pron.error_ingenuo)}). Es una estimación, no una garantía.</p></details>
  </div>`;
}

// ---------------------------------------------------------------- vista: histórico (ambos mercados en una gráfica)
async function vistaHist() {
  if (!estado.producto) { $("#contenido").innerHTML = '<p class="vacio">Agrega un insumo a tu canasta para ver su histórico.</p>'; return; }
  $("#contenido").innerHTML = '<p class="vacio">Cargando…</p>';
  const pedir = (m) => api(`/api/precios/historico?producto=${encodeURIComponent(estado.producto)}&semanas=${encodeURIComponent(estado.semanas)}&mercado=${encodeURIComponent(m)}`).catch(() => null);
  const claves = estado.mercados.map((m) => m.clave);
  const [series, comp, pronosticos] = await Promise.all([
    Promise.all(claves.map(pedir)),
    api("/api/precios/comparar?producto=" + encodeURIComponent(estado.producto)).catch(() => null),
    Promise.all(claves.map((m) => api(`/api/precios/pronostico?producto=${encodeURIComponent(estado.producto)}&mercado=${encodeURIComponent(m)}`).catch(() => null))),
  ]);
  const por = {}; claves.forEach((c, i) => { por[c] = series[i]; });
  const conDatos = claves.filter((c) => por[c] && por[c].length);
  if (!conDatos.length) { $("#contenido").innerHTML = '<h1>' + esc(estado.producto) + '</h1><p class="vacio">No hay datos de este producto.</p>'; return; }
  const mostrado = conDatos.includes(estado.mercado) ? estado.mercado : conDatos[0];
  const base = por[mostrado], ult = base[base.length - 1];
  // pronóstico del mercado mostrado, solo si el modelo se entrenó con la última semana publicada
  const pron0 = pronosticos[claves.indexOf(mostrado)];
  const pron = pron0 && pron0.fecha_dato === ult.fecha && pron0.puntos.length ? pron0 : null;
  const H_PRON = pron ? pron.puntos.length : 0;
  const todos = conDatos.flatMap((c) => por[c].map((d) => d.promedio)).concat(pron ? pron.puntos.flatMap((q) => [q.inferior, q.superior]) : []);
  const mn = Math.min(...todos), mx = Math.max(...todos), rango = (mx - mn) || 1;
  const hist = conDatos.flatMap((c) => por[c].map((d) => d.promedio)), hMin = Math.min(...hist), hMax = Math.max(...hist);   // etiquetas: solo datos reales
  const W = 334, H = 190, L = 12, R = 12, T = 28, B = 34;
  const X = (i, n) => L + (n === 1 ? 0 : i * (W - L - R) / (n - 1));
  const Y = (v) => T + (H - T - B) * (1 - (v - mn) / rango);
  const colores = { mayorista: "#1f7a4d", minorista: "#c2680a" };
  const mayor = Math.max(...conDatos.map((c) => por[c].length));
  const n = mayor + H_PRON;
  const lineas = conDatos.map((c) => {
    const s = por[c], pts = s.map((d, i) => `${X(i + (mayor - s.length), n).toFixed(1)},${Y(d.promedio).toFixed(1)}`).join(" ");
    const ultimo = s[s.length - 1];
    return `<polyline points="${pts}" fill="none" stroke="${colores[c]}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" ${c === "minorista" ? 'stroke-dasharray="7 5"' : ""}/>
      <circle cx="${X(mayor - 1, n)}" cy="${Y(ultimo.promedio)}" r="5" fill="${colores[c]}" stroke="#fff" stroke-width="2"/>`;
  }).join("");
  let capaPron = "";
  if (pron) {
    const x0 = X(mayor - 1, n), xs = pron.puntos.map((_, i) => X(mayor + i, n));
    const banda = [`${x0},${Y(ult.promedio)}`, ...pron.puntos.map((q, i) => `${xs[i].toFixed(1)},${Y(q.superior).toFixed(1)}`),
      ...pron.puntos.map((q, i) => `${xs[i].toFixed(1)},${Y(q.inferior).toFixed(1)}`).reverse()].join(" ");
    const linea = [`${x0},${Y(ult.promedio)}`, ...pron.puntos.map((q, i) => `${xs[i].toFixed(1)},${Y(q.precio).toFixed(1)}`)].join(" ");
    capaPron = `<rect x="${x0}" y="${T}" width="${W - R - x0}" height="${H - T - B}" fill="#7c3aed" opacity="0.05"/>
      <polygon points="${banda}" fill="#7c3aed" opacity="0.18"/>
      <polyline points="${linea}" fill="none" stroke="#7c3aed" stroke-width="2.5" stroke-dasharray="3 4" stroke-linecap="round"/>
      <text x="${W - R}" y="${T + 12}" font-size="10" fill="#7c3aed" text-anchor="end">pronóstico IA</text>`;
  }
  const largo = por[conDatos.reduce((a, c) => (por[c].length > por[a].length ? c : a), conDatos[0])];
  const chips = [4, 8, 12].map((n) => `<button class="chip ${estado.semanas === n ? "act" : ""}" data-sem="${n}">${n} sem</button>`).join("");
  const unidad = (estado.precios.find((p) => p.producto === estado.producto) || {}).unidad || (comp && comp.unidad) || "COP/kg";
  let nota = "";
  if (comp && comp.comparable) {
    const d = comp.diferencia_pct, igual = Math.abs(d) < 0.05;
    nota = `<div class="nota-comp">En la semana del ${fechaCorta(comp.minorista.fecha)}, la Plaza Minorista estuvo ${igual ? "al mismo nivel que" : `<b>${pct(Math.abs(d))} ${d > 0 ? "por encima" : "por debajo"}</b> de`} la Central Mayorista. <span class="tenue">Las presentaciones del producto pueden diferir entre mercados.</span></div>`;
  } else if (estado.mercados.length > 1 && conDatos.length === 1) {
    nota = `<div class="nota-comp">Este producto no tiene datos en ${esc(ETIQUETA[claves.find((c) => c !== conDatos[0])])}.</div>`;
  }
  $("#contenido").innerHTML = bannerConexion() + `<h1>${esc(estado.producto)}</h1>
    <p class="sub">Precio promedio semanal · ${esc(unidad)} · Medellín</p>
    <div class="aviso">Fuente: DANE-SIPSA · ${mesCorto(largo[0].fecha)} a ${mesCorto(largo[largo.length - 1].fecha)} de ${largo[largo.length - 1].fecha.slice(0, 4)}</div>
    <div class="seg">${chips}</div>
    <div class="card"><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Precio promedio semanal de ${esc(estado.producto)}">
      <line x1="${L}" x2="${W - R}" y1="${T}" y2="${T}" stroke="#e4e6ea"/><line x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="#e4e6ea"/>
      <text x="${L}" y="${T - 8}" font-size="10" fill="#6b7280">promedio máx. ${cop(hMax)}</text>
      <text x="${pron ? L : W - R}" y="${H - B - 6}" font-size="10" fill="#6b7280" text-anchor="${pron ? "start" : "end"}">promedio mín. ${cop(hMin)}</text>
      ${capaPron}${lineas}
      <text x="${L}" y="${H - 12}" font-size="10" fill="#6b7280">${mesCorto(largo[0].fecha)}</text>
      <text x="${W - R}" y="${H - 12}" font-size="10" fill="#6b7280" text-anchor="end">${mesCorto(pron ? pron.puntos[pron.puntos.length - 1].fecha : largo[largo.length - 1].fecha)}</text>
    </svg></div>
    <div class="leyenda">${conDatos.map((c) => `<span><i class="l-${c}"></i>${esc(ETIQUETA[c])}: ${cop(por[c][por[c].length - 1].promedio)}</span>`).join("")}</div>
    ${nota}
    ${tarjetaPronostico(pron, ult)}
    ${selectorMercado()}
    <div class="stats"><div class="stat"><small>Mín. vigente · ${esc(ETIQUETA[mostrado])}</small><b>${cop(ult.minimo)}</b></div><div class="stat"><small>Máx. vigente · ${esc(ETIQUETA[mostrado])}</small><b>${cop(ult.maximo)}</b></div></div>
    <p class="sub">Último dato publicado: ${fechaCorta(ult.fecha)} · promedio ${cop(ult.promedio)}</p>
    <button class="btn" id="btnAlerta">Crear alerta para este insumo</button>`;
  registrar("ver_historico", estado.producto);
  document.querySelectorAll("[data-sem]").forEach((b) => b.addEventListener("click", () => { estado.semanas = parseInt(b.dataset.sem); vistaHist(); }));
  ligarSelectorMercado(() => vistaHist());
  $("#btnAlerta").addEventListener("click", () => {
    if (!estado.alertas[estado.producto]) { estado.alertas[estado.producto] = { umbral: 5, activa: true }; guardar("pd_alertas", estado.alertas); }
    registrar("crear_alerta", estado.producto); ir("alertas");
  });
}

// ---------------------------------------------------------------- vista: alertas
let promptInstalar = null;
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); promptInstalar = e; if (estado.vista === "alertas") vistaAlertas(); });
window.addEventListener("appinstalled", () => { registrar("instalar_app"); promptInstalar = null; });
const esIOS = /iphone|ipad|ipod/i.test(navigator.userAgent);
const instalada = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone;

function vistaAlertas() {
  let h = `<h1>Mis alertas</h1>
    <p class="sub">Te avisamos cuando un insumo varíe más del porcentaje que definas frente a la semana anterior. Se evalúan con el mercado que tengas elegido en el Panel (${esc(etiquetaMercado())}).</p>
    <div class="aviso ambar">Por ahora las alertas se muestran en el panel. El envío por correo llegará en una siguiente versión.</div>`;
  if (!estado.canasta || !estado.canasta.length) h += '<p class="vacio">Agrega insumos a tu canasta primero.</p>';
  (estado.canasta || []).forEach((n) => {
    const a = estado.alertas[n] || { umbral: 5, activa: false };
    h += `<div class="fila-alerta" data-n="${esc(n)}"><span class="n">${esc(n)}</span>
      <input type="number" min="0.5" step="0.5" value="${umbralValido(a.umbral)}" aria-label="Umbral en % para ${esc(n)}"> %
      <label class="sw"><input type="checkbox" ${a.activa ? "checked" : ""} aria-label="Activar alerta de ${esc(n)}"><span></span></label>
      <button class="quitar">Quitar</button></div>`;
  });
  h += '<button class="btn" id="btnGuardar">Guardar alertas</button><p class="pie" id="msg"></p>';
  if (!instalada) {
    h += '<h2>Instálala en tu celular</h2>';
    if (promptInstalar) h += '<button class="btn suave" id="btnInstalar">Instalar PlazaData</button>';
    else if (esIOS) h += '<p class="pie">En iPhone: toca el botón Compartir y elige «Agregar a pantalla de inicio».</p>';
    else h += '<p class="pie">Desde el menú del navegador elige «Instalar aplicación» o «Agregar a pantalla de inicio». Así abre más rápido y funciona sin conexión con los últimos datos.</p>';
  }
  h += '<button class="enlace" id="btnComentar">¿Qué le falta a esta herramienta? Cuéntanos</button>';
  $("#contenido").innerHTML = h;
  $("#btnGuardar").addEventListener("click", () => {
    document.querySelectorAll(".fila-alerta").forEach((f) => {
      estado.alertas[f.dataset.n] = { umbral: umbralValido(f.querySelector("input[type=number]").value), activa: f.querySelector("input[type=checkbox]").checked };
    });
    guardar("pd_alertas", estado.alertas); registrar("guardar_alertas", Object.values(estado.alertas).filter((x) => x.activa).length);
    $("#msg").textContent = "Alertas guardadas. Se evalúan con los precios de la última semana.";
  });
  document.querySelectorAll(".quitar").forEach((b) => b.addEventListener("click", async () => {
    const n = b.closest(".fila-alerta").dataset.n;
    estado.canasta = estado.canasta.filter((x) => x !== n); guardar("pd_canasta", estado.canasta); registrar("quitar_insumo", n);
    if (estado.producto === n) estado.producto = estado.canasta[0] || null;
    try { await cargarPrecios(); } catch (e) {} vistaAlertas();
  }));
  const bi = $("#btnInstalar");
  if (bi) bi.addEventListener("click", async () => { promptInstalar.prompt(); try { await promptInstalar.userChoice; } catch (e) {} });
  $("#btnComentar").addEventListener("click", () => abrirComentario("alertas"));
}

// ---------------------------------------------------------------- comentarios
function abrirComentario(pantalla) {
  registrar("abrir_comentario", pantalla);
  const velo = document.createElement("div"); velo.className = "velo"; velo.setAttribute("role", "dialog"); velo.setAttribute("aria-modal", "true");
  velo.innerHTML = `<div class="hoja"><h3>¿Qué le falta a PlazaData?</h3>
    <p class="sub">Cuéntanos qué echas de menos o qué no se entiende. No escribas datos personales.</p>
    <textarea id="txtComentario" maxlength="1000" aria-label="Tu comentario" placeholder="Ej.: me gustaría comparar con el precio que yo pago…"></textarea>
    <div class="fila-btn"><button class="btn suave" id="cCancelar">Cancelar</button><button class="btn" id="cEnviar">Enviar</button></div></div>`;
  document.body.appendChild(velo);
  $("#txtComentario").focus();
  const cerrar = () => velo.remove();
  velo.addEventListener("click", (e) => { if (e.target === velo) cerrar(); });
  $("#cCancelar").addEventListener("click", cerrar);
  $("#cEnviar").addEventListener("click", async () => {
    const texto = $("#txtComentario").value.trim(); if (!texto) return;
    $("#cEnviar").disabled = true;
    try {
      const r = await fetch("/api/comentario", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cliente: estado.cliente, pantalla, texto }) });
      if (!r.ok) throw new Error();
      registrar("enviar_comentario", pantalla);
      velo.querySelector(".hoja").innerHTML = '<h3>¡Gracias!</h3><p class="sub">Tu comentario nos ayuda a mejorar la herramienta.</p><button class="btn" id="cCerrar">Cerrar</button>';
      $("#cCerrar").addEventListener("click", cerrar);
    } catch (e) { $("#cEnviar").disabled = false; alert("No se pudo enviar. Revisa tu conexión e inténtalo de nuevo."); }
  });
}

// ---------------------------------------------------------------- frescura de los datos: la app consulta al DANE al arrancar
async function cargarEstadoDatos() {
  try {
    const r = await fetch("/api/datos/estado", { cache: "no-store" });
    if (!r.ok) return;
    const nuevo = await r.json(), antes = estado.datos && estado.datos.ultima_fecha_datos;
    estado.datos = nuevo;
    if (antes && nuevo.ultima_fecha_datos && nuevo.ultima_fecha_datos > antes) {     // llegaron semanas nuevas mientras se usaba
      estado.avisoDatos = `Llegaron precios nuevos del DANE (semana del ${fechaCorta(nuevo.ultima_fecha_datos)}).`;
      if (estado.vista === "panel" || estado.vista === "top") ir(estado.vista);
    }
    if (nuevo.actualizando) setTimeout(cargarEstadoDatos, 20000);       // se vuelve a mirar hasta que termine
  } catch (e) {}
}
function lineaDatos() {
  const d = estado.datos; if (!d) return "";
  let t = d.ultima_fecha_datos ? `Datos del DANE hasta el ${fechaCorta(d.ultima_fecha_datos)}` : "";
  if (d.actualizando) t += " · buscando datos nuevos del DANE…";
  else if (d.ultimo_estado === "error") t += " · no se pudo consultar el DANE ahora; se muestran los últimos datos guardados";
  const aviso = estado.avisoDatos ? `<div class="aviso">${esc(estado.avisoDatos)}</div>` : "";
  estado.avisoDatos = null;
  return aviso + (t ? `<p class="pie datos">${esc(t)}</p>` : "");
}

// ---------------------------------------------------------------- vista: Top 10 de la semana
async function vistaTop() {
  $("#contenido").innerHTML = '<p class="vacio">Cargando…</p>';
  let d;
  try {
    if (!estado.categorias) estado.categorias = await api("/api/precios/categorias");
    const cat = estado.topCategoria ? `&categoria=${encodeURIComponent(estado.topCategoria)}` : "";
    d = await api(`/api/precios/top?mercado=${encodeURIComponent(estado.mercado)}&criterio=${estado.topCriterio}${cat}`);
  }
  catch (e) { $("#contenido").innerHTML = '<p class="vacio">No se pudo cargar. Revisa tu conexión e inténtalo de nuevo.</p>'; return; }
  const catChip = (c, t) => `<button class="chip ${estado.topCategoria === c ? "act" : ""}" data-cat="${esc(c)}">${c ? icoCat(c, "ico-chip") : ""}${esc(t)}</button>`;
  const enCanasta = new Set(estado.canasta || []);
  const crit = (c, t) => `<button class="chip ${estado.topCriterio === c ? "act" : ""}" data-crit="${c}">${t}</button>`;
  let h = bannerConexion() + hero("Top 10 de la semana", `${esc(etiquetaMercado())} · SIPSA-DANE${d.fecha ? "<br>Semana que termina el " + fechaCorta(d.fecha) : ""}`, "ranking")
    + `
    <div class="seg" role="group" aria-label="Criterio">${crit("economicos", "Más económicos")}${crit("bajaron", "Más bajaron")}</div>
    <div class="seg desliza" role="group" aria-label="Categoría">${catChip("", "Todas")}${estado.categorias.map((c) => catChip(c.clave, c.etiqueta)).join("")}</div>
    ${selectorMercado()}
    <p class="sub">${esc(d.nota)} Úsalo para pensar el menú de la semana con lo que está más barato.</p><ol class="top">`;
  d.items.forEach((i) => {
    const ya = enCanasta.has(i.producto);
    h += `<li class="item-top${i.posicion <= 3 ? " podio" : ""}" data-producto="${esc(i.producto)}"><span class="pos">${i.posicion}</span>${icoCat(i.categoria)}
      <span class="info"><b>${esc(i.producto)}</b><small>${cop(i.promedio)} ${esc(i.unidad.replace("COP/", "por "))} · ${tendencia(i)}${estado.topCategoria ? "" : ` · <span class="cat">${esc(i.categoria_etiqueta)}</span>`}</small></span>
      <button class="mas ${ya ? "ya" : ""}" data-agregar="${esc(i.producto)}" ${ya ? "disabled" : ""} aria-label="${ya ? "Ya está en tu canasta" : "Agregar " + esc(i.producto) + " a mi canasta"}">${ya ? "✓" : "+"}</button></li>`;
  });
  h += `</ol>${d.items.length ? "" : `<p class="vacio">${estado.topCriterio === "bajaron" ? "Ningún producto de esta categoría bajó de precio esta semana." : "No hay productos de esta categoría con precio por kilo esta semana."}</p>`}
    <p class="pie">Toca un producto para ver su histórico. Con «+» lo agregas a tu canasta.</p>${lineaDatos()}`;
  $("#contenido").innerHTML = h;
  registrar("ver_top", estado.topCriterio + (estado.topCategoria ? ":" + estado.topCategoria : ""));
  document.querySelectorAll("[data-crit]").forEach((b) => b.addEventListener("click", () => { estado.topCriterio = b.dataset.crit; vistaTop(); }));
  document.querySelectorAll("[data-cat]").forEach((b) => b.addEventListener("click", () => { estado.topCategoria = b.dataset.cat; vistaTop(); }));
  const activa = document.querySelector(".desliza .chip.act"); if (activa) activa.scrollIntoView({ block: "nearest", inline: "center" });
  ligarSelectorMercado(() => vistaTop());
  document.querySelectorAll(".item-top").forEach((li) => li.addEventListener("click", (e) => {
    if (e.target.closest("[data-agregar]")) return;
    estado.producto = li.dataset.producto; ir("hist");
  }));
  document.querySelectorAll("[data-agregar]").forEach((b) => b.addEventListener("click", () => {
    const n = b.dataset.agregar;
    if (!estado.canasta) estado.canasta = [];
    if (estado.canasta.includes(n) || estado.canasta.length >= 40) return;
    estado.canasta = [...estado.canasta, n]; guardar("pd_canasta", estado.canasta); registrar("agregar_insumo", n);
    b.textContent = "✓"; b.classList.add("ya"); b.disabled = true;
  }));
}

// ---------------------------------------------------------------- vista: comunidad de proveedores
const AVISO_COMUNIDAD = "Las calificaciones y los comentarios son opiniones de cada restaurante, que responde por lo que publica. PlazaData no los verifica ni los respalda.";
const estrellas = (n) => { const r = Math.round(n || 0); return `<span class="estrellas" aria-label="${r} de 5 estrellas">${"★".repeat(r)}<span class="vacias">${"☆".repeat(5 - r)}</span></span>`; };
const promedioTxt = (p) => p.promedio === null || p.promedio === undefined ? '<span class="tenue">Sin opiniones</span>'
  : `${estrellas(p.promedio)} <b>${p.promedio.toLocaleString("es-CO", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}</b> <span class="tenue">(${p.resenas})</span>`;

async function comunidadApi(metodo, ruta, cuerpo) {
  const op = { method: metodo, headers: { "X-PlazaData": "1" }, credentials: "same-origin" };
  if (cuerpo !== undefined) { op.headers["Content-Type"] = "application/json"; op.body = JSON.stringify(cuerpo); }
  const r = await fetch("/api/comunidad/" + ruta, op);
  let datos = null;
  if (r.status !== 204) { try { datos = await r.json(); } catch (e) {} }
  return { ok: r.ok, status: r.status, datos };
}
async function cargarOpciones() {
  if (estado.opciones) return estado.opciones;
  try { estado.opciones = await (await fetch("/api/comunidad/opciones")).json(); }
  catch (e) { estado.opciones = { categorias: [], motivos: [] }; }
  return estado.opciones;
}
function mensajeComunidad(r, def) {
  if (r.status === 401) return "Inicia sesión para participar.";
  if (r.status === 429) return "Hiciste muchos cambios seguidos. Espera un rato e inténtalo de nuevo.";
  const d = r.datos || {};
  if (d.detail && typeof d.detail === "object" && d.detail.mensaje) return d.detail.mensaje;
  return mensajeError(r, def);
}

async function vistaProveedores() {
  const op = await cargarOpciones(), f = estado.filtroProv;
  $("#contenido").innerHTML = hero("Proveedores", "Comunidad: califica a tus proveedores y descubre cuáles cumplen y tienen buenos precios.", "comunidad") + `
    <div class="aviso ambar">${esc(AVISO_COMUNIDAD)} <a href="/terminos#comunidad">Normas de la comunidad</a></div>
    <input class="campo" id="pBuscar" placeholder="Buscar proveedor" value="${esc(f.q)}" maxlength="60" aria-label="Buscar proveedor">
    <div class="filtros">
      <select class="campo" id="pCategoria" aria-label="Categoría"><option value="">Todas las categorías</option>
        ${op.categorias.map((c) => `<option value="${esc(c.clave)}" ${f.categoria === c.clave ? "selected" : ""}>${esc(c.etiqueta)}</option>`).join("")}</select>
      <select class="campo" id="pOrden" aria-label="Ordenar">
        ${[["mejor", "Mejor calificados"], ["mas_resenas", "Más opiniones"], ["recientes", "Recién agregados"], ["nombre", "Nombre"]]
          .map(([k, t]) => `<option value="${k}" ${f.orden === k ? "selected" : ""}>${t}</option>`).join("")}</select>
    </div>
    <div id="pLista"><p class="vacio">Cargando…</p></div>
    ${estado.usuario ? '<button class="btn borde" id="pAgregar">+ Agregar un proveedor</button>'
      : '<button class="btn suave" id="pEntrar">Inicia sesión para opinar o agregar proveedores</button>'}`;
  registrar("ver_proveedores");
  const pintar = async () => {
    const qs = new URLSearchParams({ q: f.q, orden: f.orden }); if (f.categoria) qs.set("categoria", f.categoria);
    let lista = [];
    try { const r = await fetch("/api/comunidad/proveedores?" + qs.toString()); if (!r.ok) throw new Error(); lista = await r.json(); }
    catch (e) { $("#pLista").innerHTML = '<p class="vacio">No se pudo cargar la comunidad. Revisa tu conexión.</p>'; return; }
    const franja = lista.some((p) => p.ejemplo) ? '<p class="franja-ejemplo">Incluye datos de ejemplo para la presentación</p>' : "";
    $("#pLista").innerHTML = lista.length ? franja + lista.map((p) => `<button class="prov" data-id="${p.id}">
        <b>${esc(p.nombre)}</b><small>${esc(p.categoria_etiqueta)}${p.zona ? " · " + esc(p.zona) : ""}</small>
        <span class="calif">${promedioTxt(p)}</span></button>`).join("")
      : `<p class="vacio">${f.q || f.categoria ? "No encontramos proveedores con ese filtro." : "Todavía no hay proveedores. ¡Agrega el primero!"}</p>`;
    document.querySelectorAll(".prov").forEach((b) => b.addEventListener("click", () => { estado.proveedorId = parseInt(b.dataset.id); ir("proveedor"); }));
  };
  let espera = null;
  $("#pBuscar").addEventListener("input", (e) => { f.q = e.target.value.trim(); clearTimeout(espera); espera = setTimeout(pintar, 300); });
  $("#pCategoria").addEventListener("change", (e) => { f.categoria = e.target.value; pintar(); });
  $("#pOrden").addEventListener("change", (e) => { f.orden = e.target.value; pintar(); });
  const ag = $("#pAgregar"); if (ag) ag.addEventListener("click", formularioProveedor);
  const en = $("#pEntrar"); if (en) en.addEventListener("click", () => { modoCuenta = "ingresar"; ir("cuenta"); });
  pintar();
}

async function formularioProveedor() {
  const op = await cargarOpciones();
  if (!estado.usuario.nombre_restaurante) { pedirNombreRestaurante(formularioProveedor); return; }
  $("#contenido").innerHTML = `<h1>Agregar proveedor</h1>
    <p class="sub">Antes de agregarlo, búscalo en la lista: si ya está, deja tu opinión ahí.</p>
    <form id="fProv" novalidate>
      <label class="etiqueta">Nombre del proveedor<input class="campo" id="fpNombre" maxlength="80" autocomplete="off"></label>
      <label class="etiqueta">Categoría<select class="campo" id="fpCategoria">
        ${op.categorias.map((c) => `<option value="${esc(c.clave)}">${esc(c.etiqueta)}</option>`).join("")}</select></label>
      <label class="etiqueta">Dónde vende (opcional)<input class="campo" id="fpZona" maxlength="80" placeholder="Ej.: Central Mayorista, bodega 12"></label>
      <p class="pie">No publiques teléfonos ni datos personales de nadie.</p>
      <button class="btn" type="submit">Agregar</button>
      <button class="btn suave" type="button" id="fpCancelar">Cancelar</button>
      <p class="error" id="fpError" role="alert"></p>
    </form>`;
  $("#fpCancelar").addEventListener("click", () => ir("proveedores"));
  $("#fProv").addEventListener("submit", async (e) => {
    e.preventDefault();
    const nombre = $("#fpNombre").value.trim(), err = $("#fpError");
    if (nombre.length < 2) { err.textContent = "Escribe el nombre del proveedor."; return; }
    let r = null;
    try { r = await comunidadApi("POST", "proveedores", { nombre, categoria: $("#fpCategoria").value, zona: $("#fpZona").value.trim() || null }); } catch (x) {}
    if (!r) { err.textContent = "Sin conexión. Inténtalo de nuevo."; return; }
    if (r.status === 409 && r.datos && r.datos.detail && r.datos.detail.proveedor_id) {    // ya existía: se abre el existente
      estado.proveedorId = r.datos.detail.proveedor_id; ir("proveedor", "Ese proveedor ya estaba en la comunidad: deja aquí tu opinión."); return;
    }
    if (!r.ok) { err.textContent = mensajeComunidad(r, "No se pudo agregar."); return; }
    registrar("crear_proveedor", r.datos.categoria);
    estado.proveedorId = r.datos.id; ir("proveedor", "Proveedor agregado. Ahora cuéntales a otros restaurantes cómo te ha ido.");
  });
}

function pedirNombreRestaurante(despues) {
  $("#contenido").innerHTML = `<h1>Nombre de tu restaurante</h1>
    <p class="sub">Tus opiniones aparecen con el nombre de tu restaurante: así los demás saben quién opina.</p>
    <form id="fNombreRest" novalidate>
      <label class="etiqueta">Nombre del restaurante<input class="campo" id="fnNombre" maxlength="80" autocomplete="organization"></label>
      <button class="btn" type="submit">Guardar y continuar</button>
      <button class="btn suave" type="button" id="fnCancelar">Cancelar</button>
      <p class="error" id="fnError" role="alert"></p>
    </form>`;
  $("#fnCancelar").addEventListener("click", () => ir("proveedores"));
  $("#fNombreRest").addEventListener("submit", async (e) => {
    e.preventDefault();
    const n = $("#fnNombre").value.trim();
    if (n.length < 2) { $("#fnError").textContent = "Escribe el nombre del restaurante."; return; }
    let r = null; try { r = await cuentaApi("PUT", "perfil", { nombre_restaurante: n }); } catch (x) {}
    if (!r || !r.ok) { $("#fnError").textContent = r ? mensajeError(r, "No se pudo guardar.") : "Sin conexión."; return; }
    estado.usuario = r.datos; pintarBotonCuenta(); despues();
  });
}

async function vistaProveedor(aviso) {
  $("#contenido").innerHTML = '<p class="vacio">Cargando…</p>';
  const r = await comunidadApi("GET", "proveedores/" + encodeURIComponent(estado.proveedorId)).catch(() => null);
  if (!r || !r.ok) { $("#contenido").innerHTML = '<p class="vacio">No se pudo cargar el proveedor.</p><button class="btn suave" id="volverProv">Volver</button>';
    $("#volverProv").addEventListener("click", () => ir("proveedores")); return; }
  const d = r.datos, p = d.proveedor, mia = d.resenas.find((x) => x.es_mia);
  const total = Object.values(d.distribucion).reduce((a, b) => a + b, 0) || 1;
  let h = `<button class="enlace" id="volverProv">← Proveedores</button>
    ${aviso ? `<div class="aviso">${esc(aviso)}</div>` : ""}
    <h1>${esc(p.nombre)}</h1><p class="sub">${esc(p.categoria_etiqueta)}${p.zona ? " · " + esc(p.zona) : ""}</p>
    ${p.ejemplo ? '<p class="franja-ejemplo">Datos de ejemplo para la presentación</p>' : ""}
    <div class="resumen-calif"><div class="grande">${p.promedio === undefined || p.promedio === null ? "–" : p.promedio.toLocaleString("es-CO", { minimumFractionDigits: 1 })}
      <small>${p.resenas} ${p.resenas === 1 ? "opinión" : "opiniones"}</small></div>
      <div class="barras">${["5", "4", "3", "2", "1"].map((e) => [e, d.distribucion[e] || 0]).map(([e, n]) => `<div class="barra"><span>${e}★</span><i><b data-w="${Math.round(n / total * 100)}"></b></i><span>${n}</span></div>`).join("")}</div></div>
    <div class="aviso ambar">${esc(d.aviso)}</div>
    <h2>${mia ? "Tu opinión" : "Califica a este proveedor"}</h2>`;
  if (!estado.usuario) h += '<button class="btn suave" id="pvEntrar">Inicia sesión para opinar</button>';
  else {
    const e0 = mia ? mia.estrellas : 0;
    h += `${mia && mia.oculta ? '<div class="aviso alerta">Tu opinión está oculta mientras se revisan reportes de otros restaurantes. Si la editas, vuelve a publicarse.</div>' : ""}
      <form id="fResena" novalidate>
        <div class="selector-estrellas" role="radiogroup" aria-label="Calificación">${[1, 2, 3, 4, 5].map((n) =>
          `<button type="button" class="est ${n <= e0 ? "on" : ""}" data-est="${n}" role="radio" aria-checked="${n === e0}" aria-label="${n} estrella${n > 1 ? "s" : ""}">★</button>`).join("")}</div>
        <textarea class="campo area" id="frComentario" maxlength="600" placeholder="¿Cómo te ha ido? Precio, calidad, cumplimiento, trato… (opcional)">${mia && mia.comentario ? esc(mia.comentario) : ""}</textarea>
        <p class="pie">Publicas como <b>${esc(estado.usuario.nombre_restaurante || "tu restaurante")}</b>. Opina sobre tu experiencia; no publiques datos personales ni insultos. <a href="/terminos#comunidad" target="_blank" rel="noopener">Normas</a></p>
        <button class="btn" type="submit">${mia ? "Actualizar mi opinión" : "Publicar opinión"}</button>
        ${mia ? '<button class="btn suave" type="button" id="frBorrar">Borrar mi opinión</button>' : ""}
        <p class="error" id="frError" role="alert"></p>
      </form>`;
  }
  const otras = d.resenas.filter((x) => !x.es_mia);
  h += `<h2>Opiniones de otros restaurantes (${otras.length})</h2>`;
  h += otras.length ? otras.map((x) => `<div class="opinion"><div class="cab"><b>${esc(x.autor)}</b>${estrellas(x.estrellas)}</div>
      <small class="tenue">${fechaCorta(x.fecha)}${x.editada ? " · editada" : ""}</small>
      ${x.comentario ? `<p>${esc(x.comentario)}</p>` : ""}
      ${estado.usuario ? (x.reportada_por_mi ? '<span class="tenue mini">Reportaste esta opinión</span>' : `<button class="enlace mini" data-reportar="${x.id}">Reportar</button>`) : ""}</div>`).join("")
    : '<p class="vacio">Aún no hay opiniones de otros restaurantes.</p>';
  $("#contenido").innerHTML = h;
  document.querySelectorAll("[data-w]").forEach((b) => { b.style.width = b.dataset.w + "%"; });   // sin estilos en línea (CSP)
  registrar("ver_proveedor");
  $("#volverProv").addEventListener("click", () => ir("proveedores"));
  const ent = $("#pvEntrar"); if (ent) ent.addEventListener("click", () => { modoCuenta = "ingresar"; ir("cuenta"); });
  document.querySelectorAll("[data-reportar]").forEach((b) => b.addEventListener("click", () => abrirReporte(parseInt(b.dataset.reportar))));
  const form = $("#fResena"); if (!form) return;
  let elegidas = mia ? mia.estrellas : 0;
  document.querySelectorAll(".est").forEach((b) => b.addEventListener("click", () => {
    elegidas = parseInt(b.dataset.est);
    document.querySelectorAll(".est").forEach((x) => { const n = parseInt(x.dataset.est); x.classList.toggle("on", n <= elegidas); x.setAttribute("aria-checked", String(n === elegidas)); });
  }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#frError");
    if (!estado.usuario.nombre_restaurante) { pedirNombreRestaurante(() => ir("proveedor")); return; }
    if (!elegidas) { err.textContent = "Elige de 1 a 5 estrellas."; return; }
    let r2 = null;
    try { r2 = await comunidadApi("PUT", `proveedores/${estado.proveedorId}/mi-resena`, { estrellas: elegidas, comentario: $("#frComentario").value.trim() || null }); } catch (x) {}
    if (!r2) { err.textContent = "Sin conexión. Inténtalo de nuevo."; return; }
    if (!r2.ok) { err.textContent = mensajeComunidad(r2, "No se pudo publicar."); return; }
    registrar("publicar_resena", String(elegidas));
    vistaProveedor("¡Gracias! Tu opinión ayuda a otros restaurantes.");
  });
  const borrar = $("#frBorrar");
  if (borrar) borrar.addEventListener("click", async () => {
    if (!confirm("¿Borrar tu opinión sobre este proveedor?")) return;
    const r3 = await comunidadApi("DELETE", `proveedores/${estado.proveedorId}/mi-resena`).catch(() => null);
    if (r3 && r3.ok) vistaProveedor("Tu opinión fue borrada."); else $("#frError").textContent = "No se pudo borrar.";
  });
}

async function abrirReporte(resenaId) {
  const op = await cargarOpciones();
  const velo = document.createElement("div"); velo.className = "velo"; velo.setAttribute("role", "dialog"); velo.setAttribute("aria-modal", "true");
  velo.innerHTML = `<div class="hoja"><h3>Reportar opinión</h3>
    <p class="sub">Si varios restaurantes la reportan, se oculta hasta que la revisemos.</p>
    ${op.motivos.map((m, i) => `<label class="check"><input type="radio" name="motivo" value="${esc(m.clave)}" ${i === 0 ? "checked" : ""}><span>${esc(m.etiqueta)}</span></label>`).join("")}
    <div class="fila-btn"><button class="btn suave" id="rCancelar">Cancelar</button><button class="btn" id="rEnviar">Reportar</button></div></div>`;
  document.body.appendChild(velo);
  const cerrar = () => velo.remove();
  velo.addEventListener("click", (e) => { if (e.target === velo) cerrar(); });
  $("#rCancelar").addEventListener("click", cerrar);
  $("#rEnviar").addEventListener("click", async () => {
    const motivo = (velo.querySelector("input[name=motivo]:checked") || {}).value;
    const r = await comunidadApi("POST", `resenas/${resenaId}/reportar`, { motivo }).catch(() => null);
    cerrar();
    if (r && r.ok) { registrar("reportar_resena", motivo); vistaProveedor("Gracias por avisar. Revisaremos esa opinión."); }
    else alert(r ? mensajeComunidad(r, "No se pudo reportar.") : "Sin conexión.");
  });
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
    const form = input.closest("form");     // al enviar, se vuelve a ocultar (el navegador no la guarda como texto visible)
    if (form) form.addEventListener("submit", () => { input.type = "password"; pintar(); });
    pintar(); caja.appendChild(boton);
  });
}

// ---------------------------------------------------------------- cuenta (opcional): cada usuario tiene su canasta y sus alertas
// La sesión vive en una cookie HttpOnly que este código no puede leer. Las escrituras llevan la cabecera X-PlazaData (anti-CSRF).
let temporizadorSync = null, aplicandoServidor = false, modoCuenta = "ingresar";

async function cuentaApi(metodo, ruta, cuerpo) {
  const op = { method: metodo, headers: { "X-PlazaData": "1" }, credentials: "same-origin" };
  if (cuerpo !== undefined) { op.headers["Content-Type"] = "application/json"; op.body = JSON.stringify(cuerpo); }
  const r = await fetch("/api/cuenta/" + ruta, op);
  let datos = null;
  if (r.status !== 204) { try { datos = await r.json(); } catch (e) {} }
  return { ok: r.ok, status: r.status, datos };
}
function mensajeError(res, def) {
  if (res.status === 429) return "Demasiados intentos. Espera unos minutos e inténtalo de nuevo.";
  const d = res.datos || {};
  if (d.errores && d.errores.length) {
    const e = d.errores[0];
    if (e.campo === "correo") return "Escribe un correo válido.";
    return String(e.mensaje || def).replace(/^Value error, /, "");
  }
  return typeof d.detail === "string" ? d.detail : def;
}

const prefsActuales = () => ({ mercado: estado.mercado, canasta: estado.canasta || [], alertas: estado.alertas });
function programarSync() {
  if (!estado.usuario || aplicandoServidor) return;
  clearTimeout(temporizadorSync);
  temporizadorSync = setTimeout(subirPreferencias, 400);      // agrupa cambios seguidos en un solo envío
}
async function subirPreferencias() {
  if (!estado.usuario) return;
  try {
    const r = await cuentaApi("PUT", "preferencias", prefsActuales());
    if (r.status === 401) estado.usuario = null;              // la sesión venció: se sigue usando el dispositivo
  } catch (e) {}                                               // sin conexión: queda en el dispositivo y se sube en el próximo cambio
}
function aplicarPreferencias(p) {
  aplicandoServidor = true;
  estado.mercado = estado.mercados.some((m) => m.clave === p.mercado) ? p.mercado : ((estado.mercados[0] || {}).clave || "mayorista");
  estado.canasta = p.canasta.length ? p.canasta.filter(esTextoCorto).slice(0, 40) : null;
  estado.alertas = {};
  Object.keys(p.alertas || {}).slice(0, 60).forEach((k) => {
    if (esTextoCorto(k)) estado.alertas[k] = { umbral: umbralValido(p.alertas[k].umbral), activa: p.alertas[k].activa === true };
  });
  guardar("pd_mercado", estado.mercado); guardar("pd_canasta", estado.canasta); guardar("pd_alertas", estado.alertas);
  aplicandoServidor = false;
  estado.producto = (estado.canasta && estado.canasta[0]) || null;
}
// Al entrar: si la cuenta aún no tiene canasta, se sube la de este dispositivo; si ya tiene, manda la de la cuenta.
async function sincronizarAlEntrar() {
  const r = await cuentaApi("GET", "preferencias");
  if (!r.ok || !r.datos) return;
  if (!r.datos.canasta.length && estado.canasta && estado.canasta.length) await subirPreferencias();
  else aplicarPreferencias(r.datos);
}
// Al salir se borran del dispositivo la canasta y las alertas, para que la siguiente persona no vea las de otra.
function limpiarDatosLocales() {
  clearTimeout(temporizadorSync);
  CLAVES_CUENTA.forEach((k) => { try { localStorage.removeItem(k); } catch (e) {} });
  estado.canasta = null; estado.alertas = {}; estado.producto = null; estado.precios = []; estado.borrador = new Set();
}
async function cerrarSesion() {
  try { await cuentaApi("POST", "salir"); } catch (e) {}
  registrar("cerrar_sesion");
  limpiarDatosLocales(); estado.usuario = null; modoCuenta = "ingresar"; pintarBotonCuenta();
  ir("cuenta", "Cerraste sesión. Tu canasta sigue guardada en tu cuenta.");
}

function vistaCuenta(aviso) {
  const banner = aviso ? `<div class="aviso">${esc(aviso)}</div>` : "";
  if (modoCuenta === "restablecer") return vistaRestablecer(banner);   // también con una sesión abierta en este equipo
  if (estado.usuario) {
    const u = estado.usuario;
    $("#contenido").innerHTML = `<h1>Mi cuenta</h1>${banner}
      <div class="perfil"><b>${esc(u.nombre_restaurante || "Mi restaurante")}</b><span>${esc(u.correo)}</span></div>
      <p class="sub">Tu canasta, tus alertas y el mercado elegido se guardan en tu cuenta. Entra con el mismo correo desde otro celular o computador y los verás iguales.</p>
      <form id="formPerfil" novalidate>
        <label class="etiqueta">Nombre del restaurante (aparece en tus opiniones de proveedores)<input class="campo" id="pfNombre" maxlength="80" value="${esc(u.nombre_restaurante || "")}" autocomplete="organization"></label>
        <button class="btn suave" type="submit">Guardar nombre</button>
        <p class="error" id="pfMsg" role="status"></p>
      </form>
      <button class="btn suave" id="btnSalir">Cerrar sesión</button>
      <h2>Eliminar mi cuenta</h2>
      <p class="sub">Borra del servidor tu cuenta, tu canasta y tus alertas. No se puede deshacer.</p>
      <form id="formEliminar" novalidate>
        <label class="etiqueta">Escribe tu contraseña para confirmar<input class="campo" type="password" id="clEliminar" autocomplete="current-password" maxlength="128"></label>
        <button class="btn peligro" type="submit">Eliminar mi cuenta</button>
        <p class="error" id="errEliminar" role="alert"></p>
      </form>`;
    agregarOjos($("#contenido"));
    $("#btnSalir").addEventListener("click", cerrarSesion);
    $("#formPerfil").addEventListener("submit", async (e) => {
      e.preventDefault();
      const n = $("#pfNombre").value.trim();
      if (n.length < 2) { $("#pfMsg").textContent = "Escribe el nombre del restaurante."; return; }
      let r = null; try { r = await cuentaApi("PUT", "perfil", { nombre_restaurante: n }); } catch (x) {}
      if (!r || !r.ok) { $("#pfMsg").textContent = r ? mensajeError(r, "No se pudo guardar.") : "Sin conexión."; return; }
      estado.usuario = r.datos; pintarBotonCuenta(); vistaCuenta("Nombre guardado.");
    });
    $("#formEliminar").addEventListener("submit", async (e) => {
      e.preventDefault();
      const clave = $("#clEliminar").value, err = $("#errEliminar");
      if (!clave) { err.textContent = "Escribe tu contraseña."; return; }
      if (!confirm("¿Seguro? Se borrarán tu cuenta, tu canasta y tus alertas.")) return;
      let r = null; try { r = await cuentaApi("POST", "eliminar", { clave }); } catch (x) {}
      if (!r) { err.textContent = "Sin conexión. Inténtalo de nuevo."; return; }
      if (!r.ok) { err.textContent = mensajeError(r, "No se pudo eliminar la cuenta."); return; }
      limpiarDatosLocales(); estado.usuario = null; pintarBotonCuenta();
      vistaCuenta("Tu cuenta y tus datos fueron eliminados.");
    });
    return;
  }
  if (modoCuenta === "recuperar") return vistaRecuperar(banner);
  const reg = modoCuenta === "registro";
  $("#contenido").innerHTML = `<div class="bienvenida"><img src="/static/img/logo.svg" alt="" width="64" height="64"><h1>${reg ? "Crear cuenta" : "Iniciar sesión"}</h1></div>${banner}
    <p class="sub">Con una cuenta, tu canasta y tus alertas te siguen a cualquier dispositivo, y cada persona del restaurante puede tener la suya. Sin cuenta, la app funciona igual y guarda todo solo en este dispositivo.</p>
    <div class="seg" role="group" aria-label="Opción de cuenta">
      <button class="chip ${reg ? "" : "act"}" data-modo="ingresar">Ingresar</button>
      <button class="chip ${reg ? "act" : ""}" data-modo="registro">Crear cuenta</button>
    </div>
    <form id="formCuenta" novalidate>
      ${reg ? '<label class="etiqueta">Nombre del restaurante (opcional)<input class="campo" id="fNombre" maxlength="80" autocomplete="organization"></label>' : ""}
      <label class="etiqueta">Correo<input class="campo" type="email" id="fCorreo" maxlength="254" autocomplete="email"></label>
      <label class="etiqueta">Contraseña${reg ? " (mínimo 10 caracteres)" : ""}<input class="campo" type="password" id="fClave" maxlength="128" autocomplete="${reg ? "new-password" : "current-password"}"></label>
      ${reg ? '<label class="check"><input type="checkbox" id="fAcepta"><span>Acepto los <a href="/terminos" target="_blank" rel="noopener">términos de uso</a> y autorizo el tratamiento de mis datos según la <a href="/privacidad" target="_blank" rel="noopener">política de tratamiento de datos</a> (Ley 1581 de 2012). Puedo eliminar mi cuenta cuando quiera.</span></label>' : ""}
      <button class="btn" type="submit" id="fEnviar">${reg ? "Crear cuenta" : "Ingresar"}</button>
      <p class="error" id="fError" role="alert"></p>
    </form>
    ${reg ? "" : '<button class="enlace" id="btnOlvide">¿Olvidaste tu contraseña?</button>'}`;
  agregarOjos($("#contenido"));
  const olv = $("#btnOlvide"); if (olv) olv.addEventListener("click", () => { modoCuenta = "recuperar"; vistaCuenta(); });
  document.querySelectorAll("[data-modo]").forEach((b) => b.addEventListener("click", () => { modoCuenta = b.dataset.modo; vistaCuenta(); }));
  $("#formCuenta").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#fError"); err.textContent = "";
    const correo = $("#fCorreo").value.trim(), clave = $("#fClave").value;
    if (!correo || !clave) { err.textContent = "Escribe tu correo y tu contraseña."; return; }
    let cuerpo = { correo, clave };
    if (reg) {
      if (clave.length < 10) { err.textContent = "La contraseña debe tener al menos 10 caracteres."; return; }
      if (!$("#fAcepta").checked) { err.textContent = "Debes autorizar el tratamiento de datos para crear la cuenta."; return; }
      cuerpo = { ...cuerpo, nombre_restaurante: $("#fNombre").value.trim() || null, acepta_datos: true };
    }
    $("#fEnviar").disabled = true;
    let r = null; try { r = await cuentaApi("POST", reg ? "registro" : "ingresar", cuerpo); } catch (x) {}
    $("#fEnviar").disabled = false;
    if (!r) { err.textContent = "Sin conexión. Inténtalo de nuevo."; return; }
    if (!r.ok) { err.textContent = mensajeError(r, "No se pudo completar. Inténtalo de nuevo."); return; }
    estado.usuario = r.datos; pintarBotonCuenta();
    registrar(reg ? "crear_cuenta" : "iniciar_sesion");
    try { await sincronizarAlEntrar(); } catch (x) {}
    ir(estado.canasta === null ? "canasta" : "panel");
  });
}

// ---------------------------------------------------------------- olvidé mi contraseña
// El enlace del correo trae el token después de «#»: no viaja al servidor como parte de la URL ni queda en el historial.
let tokenRestablecer = null;
function leerTokenDeLaUrl() {
  const m = /^#restablecer=([A-Za-z0-9_-]{20,100})$/.exec(location.hash);
  if (location.hash.startsWith("#restablecer=")) history.replaceState(null, "", location.pathname);
  return m ? m[1] : null;
}
function vistaRecuperar(banner) {
  $("#contenido").innerHTML = `<h1>Recuperar contraseña</h1>${banner}
    <p class="sub">Escribe el correo de tu cuenta. Te enviaremos un enlace para crear una contraseña nueva; vence en 30 minutos y sirve una sola vez.</p>
    <form id="formRecuperar" novalidate>
      <label class="etiqueta">Correo<input class="campo" type="email" id="rCorreo" maxlength="254" autocomplete="email"></label>
      <button class="btn" type="submit" id="rEnviar">Enviar enlace</button>
      <p class="error" id="rError" role="alert"></p>
    </form>
    <button class="enlace" id="btnVolverIngreso">Volver a iniciar sesión</button>`;
  $("#btnVolverIngreso").addEventListener("click", () => { modoCuenta = "ingresar"; vistaCuenta(); });
  $("#formRecuperar").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#rError"), correo = $("#rCorreo").value.trim();
    err.textContent = "";
    if (!correo) { err.textContent = "Escribe tu correo."; return; }
    $("#rEnviar").disabled = true;
    let r = null; try { r = await cuentaApi("POST", "recuperar", { correo }); } catch (x) {}
    $("#rEnviar").disabled = false;
    if (!r) { err.textContent = "Sin conexión. Inténtalo de nuevo."; return; }
    if (!r.ok) { err.textContent = mensajeError(r, "No se pudo enviar. Inténtalo de nuevo."); return; }
    registrar("pedir_recuperacion");
    modoCuenta = "ingresar";
    vistaCuenta((r.datos && r.datos.mensaje) || "Si ese correo tiene una cuenta, te enviamos un enlace.");
  });
}
function vistaRestablecer(banner) {
  if (!tokenRestablecer) { modoCuenta = "recuperar"; return vistaRecuperar(banner); }
  $("#contenido").innerHTML = `<h1>Crea una contraseña nueva</h1>${banner}
    <p class="sub">Al guardarla se cerrará la sesión en todos los dispositivos donde tu cuenta estaba abierta.</p>
    <form id="formRestablecer" novalidate>
      <label class="etiqueta">Contraseña nueva (mínimo 10 caracteres)<input class="campo" type="password" id="nClave" maxlength="128" autocomplete="new-password"></label>
      <label class="etiqueta">Repite la contraseña<input class="campo" type="password" id="nClave2" maxlength="128" autocomplete="new-password"></label>
      <button class="btn" type="submit" id="nEnviar">Guardar contraseña</button>
      <p class="error" id="nError" role="alert"></p>
    </form>`;
  agregarOjos($("#contenido"));
  $("#formRestablecer").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#nError"), clave = $("#nClave").value;
    err.textContent = "";
    if (clave.length < 10) { err.textContent = "La contraseña debe tener al menos 10 caracteres."; return; }
    if (clave !== $("#nClave2").value) { err.textContent = "Las dos contraseñas no coinciden."; return; }
    $("#nEnviar").disabled = true;
    let r = null; try { r = await cuentaApi("POST", "restablecer", { token: tokenRestablecer, clave }); } catch (x) {}
    $("#nEnviar").disabled = false;
    if (!r) { err.textContent = "Sin conexión. Inténtalo de nuevo."; return; }
    if (r.status === 400) {
      tokenRestablecer = null; modoCuenta = "recuperar";
      vistaCuenta("El enlace no es válido o ya venció. Pide uno nuevo."); return;
    }
    if (!r.ok) { err.textContent = mensajeError(r, "No se pudo guardar. Inténtalo de nuevo."); return; }
    tokenRestablecer = null;
    if (estado.usuario) { limpiarDatosLocales(); estado.usuario = null; pintarBotonCuenta(); }
    registrar("restablecer_clave");
    modoCuenta = "ingresar";
    vistaCuenta("Listo: tu contraseña cambió. Inicia sesión con la nueva.");
  });
}

// ---------------------------------------------------------------- navegación
async function ir(vista, aviso) {
  estado.vista = vista;
  const primeraVez = vista === "canasta" && estado.canasta === null;
  $("#nav").classList.toggle("oculto", primeraVez);
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("act", b.dataset.vista === vista));
  window.scrollTo(0, 0);
  if (vista === "canasta") { if (!estado.borrador.size || estado.canasta !== null) estado.borrador = new Set(estado.canasta || []); vistaCanasta(); }
  else if (vista === "panel") {
    try { await cargarPrecios(); vistaPanel(); }
    catch (e) { $("#contenido").innerHTML = '<p class="vacio">No se pudo cargar. Revisa tu conexión e inténtalo de nuevo.</p>'; }
  }
  else if (vista === "hist") vistaHist();
  else if (vista === "top") vistaTop();
  else if (vista === "proveedores") vistaProveedores();
  else if (vista === "proveedor") vistaProveedor(aviso);
  else if (vista === "cuenta") vistaCuenta(aviso);
  else vistaAlertas();
  $("#btnCuenta").classList.toggle("act", vista === "cuenta");
  if (vista === "proveedor") document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("act", b.dataset.vista === "proveedores"));
}
function pintarBotonCuenta() {
  const u = estado.usuario;
  $("#btnCuenta").textContent = u ? (u.nombre_restaurante || "Mi cuenta").slice(0, 18) : "Ingresar";
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => ir(b.dataset.vista)));
$("#btnTitulo").addEventListener("click", () => ir("canasta"));
$("#btnCuenta").addEventListener("click", () => ir("cuenta"));

async function iniciar() {
  tokenRestablecer = leerTokenDeLaUrl();
  try { estado.mercados = await api("/api/mercados"); } catch (e) { estado.mercados = [{ clave: "mayorista", etiqueta: "Central Mayorista" }]; }
  if (!estado.mercados.length) estado.mercados = [{ clave: "mayorista", etiqueta: "Central Mayorista" }];
  if (!estado.mercados.some((m) => m.clave === estado.mercado)) estado.mercado = estado.mercados[0].clave;
  try {                                                        // ¿hay una sesión abierta? Entonces manda la canasta de la cuenta
    const r = await cuentaApi("GET", "yo");
    if (r.ok) { estado.usuario = r.datos; await sincronizarAlEntrar(); }
  } catch (e) {}
  pintarBotonCuenta();
  cargarEstadoDatos();
  registrar("abrir_app");
  if (tokenRestablecer) { modoCuenta = "restablecer"; ir("cuenta"); return; }
  ir(estado.canasta === null ? "canasta" : "panel");
}
// Si el enlace de recuperación se abre en una pestaña donde la app ya estaba abierta, solo cambia el «#».
window.addEventListener("hashchange", () => {
  const t = leerTokenDeLaUrl();
  if (t) { tokenRestablecer = t; modoCuenta = "restablecer"; ir("cuenta"); }
});
// Al perder o recuperar la conexión se vuelve a pintar la pantalla (salvo mientras se edita la canasta).
["online", "offline"].forEach((ev) => window.addEventListener(ev, () => { if (["panel", "hist", "top", "alertas"].includes(estado.vista)) ir(estado.vista); }));
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
iniciar();

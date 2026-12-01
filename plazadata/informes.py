"""Informes del emprendimiento: ¿la usan?, ¿cada cuánto?, ¿vuelven?, ¿qué hacen?, ¿la comunidad crece?

Todo se calcula con la medición anónima (identificador aleatorio por navegador), las cuentas y la comunidad.
Ningún informe muestra correos ni permite saber quién es cada persona.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Engine

from .comunidad import ComunidadRepository
from .modelos import ModelosRepository, comparar_con_ingenuo, veredicto
from .domain import CATEGORIAS_ALIMENTO, CATEGORIAS_PROVEEDOR, MERCADOS, PATRON_CORREO_DEMO, PREFIJO_CLIENTE_EJEMPLO, categoria_de
from .repositories import fecha_iso

UTC_COLOMBIA = timedelta(hours=-5)
DIAS = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
FRANJAS = (("Madrugada (0–6 h)", 0, 6), ("Mañana (6–12 h)", 6, 12), ("Tarde (12–18 h)", 12, 18), ("Noche (18–24 h)", 18, 24))
ETIQUETAS_EVENTO: dict[str, str] = {
    "abrir_app": "Abrir la app", "completar_canasta": "Armar la canasta por primera vez", "agregar_insumo": "Agregar un insumo",
    "quitar_insumo": "Quitar un insumo", "cambiar_mercado": "Cambiar de mercado", "ver_historico": "Ver el histórico",
    "crear_alerta": "Crear una alerta", "guardar_alertas": "Guardar alertas", "abrir_comentario": "Abrir comentarios",
    "enviar_comentario": "Enviar un comentario", "instalar_app": "Instalar la app", "crear_cuenta": "Crear cuenta",
    "iniciar_sesion": "Iniciar sesión", "cerrar_sesion": "Cerrar sesión", "ver_top": "Ver el Top 10",
    "ver_proveedores": "Ver proveedores", "ver_proveedor": "Ver un proveedor", "crear_proveedor": "Agregar un proveedor",
    "publicar_resena": "Publicar una opinión", "reportar_resena": "Reportar una opinión",
}
#: Pasos del embudo: (etiqueta, eventos que cuentan como haber llegado a ese paso).
EMBUDO: tuple[tuple[str, frozenset[str]], ...] = (
    ("Abrió la app", frozenset({"abrir_app"})),
    ("Armó su canasta", frozenset({"completar_canasta"})),
    ("Consultó precios a fondo (histórico o Top 10)", frozenset({"ver_historico", "ver_top"})),
    ("Configuró alertas", frozenset({"crear_alerta", "guardar_alertas"})),
    ("Creó una cuenta", frozenset({"crear_cuenta"})),
    ("Participó en la comunidad", frozenset({"publicar_resena", "crear_proveedor"})),
)


# ---------------------------------------------------------------- modelos de salida
class Kpi(BaseModel):
    clave: str
    etiqueta: str
    valor: Optional[float]
    detalle: str = ""


class SemanaInforme(BaseModel):
    semana_desde: str
    activos: int
    nuevos: int
    recurrentes: int
    aperturas: int
    cuentas_nuevas: int
    opiniones_nuevas: int


class Cohorte(BaseModel):
    semana_desde: str
    usuarios: int
    retencion: list[Optional[float]]          # % activos en la semana 1, 2, 3 y 4 después de empezar


class Fila(BaseModel):
    etiqueta: str
    valor: float
    pct: Optional[float] = None


class Meta(BaseModel):
    indicador: str
    valor: Optional[float]
    meta: float
    unidad: str
    cumple: Optional[bool]
    nota: str


class Actualizacion(BaseModel):
    origen: str
    iniciada_en: str
    estado: str
    filas: Optional[int] = None
    ultima_fecha: Optional[str] = None
    semanas_nuevas: Optional[int] = None
    mensaje: Optional[str] = None


class FilaProveedor(BaseModel):
    posicion: int
    nombre: str
    categoria: str
    zona: str
    promedio: Optional[float]
    opiniones: int
    puntaje: Optional[float]   # promedio bayesiano: no premia a quien tiene pocas opiniones
    pct_cinco: Optional[float]
    pct_bajas: Optional[float]
    sello: str
    ejemplo: bool = False


class FilaDemanda(BaseModel):
    producto: str
    categoria: str
    consultas: int          # veces que abrieron su histórico
    canastas: int           # canastas (cuentas) que lo tienen
    agregados: int          # veces que lo agregaron a una canasta
    alertas: int            # alertas de precio configuradas: sensibilidad al precio
    interes: int            # consultas + agregados + 2 × canastas + 3 × alertas


class FilaCategoria(BaseModel):
    categoria: str
    interes: int
    pct_interes: Optional[float]
    vistas_top: int
    proveedores: int
    opiniones: int
    promedio: Optional[float]
    lectura: str


class FilaZona(BaseModel):
    zona: str
    proveedores: int
    opiniones: int
    promedio: Optional[float]


class Mercado(BaseModel):
    """Inteligencia de mercado: agregada y anónima (no identifica personas). Base para pauta, alianzas y decisiones."""
    hallazgos: list[str]
    proveedores: list[FilaProveedor]
    demanda: list[FilaDemanda]
    categorias: list[FilaCategoria]
    zonas: list[FilaZona]
    criterios_top: list[Fila]


class FilaModelo(BaseModel):
    producto: str
    mercado: str
    modelo: Optional[str]
    error_modelo: Optional[float]
    error_ingenuo: Optional[float]
    cobertura: Optional[float]
    veredicto: str
    cambio_ultimo: Optional[float]
    cambio_tipico: Optional[float]
    z: Optional[float]
    inusual: bool
    pronostico: Optional[float]
    inferior: Optional[float]
    superior: Optional[float]


class ModelosIA(BaseModel):
    """Resultados del último entrenamiento (entrenar_modelos.py): pronóstico ETS y variaciones inusuales."""
    entrenado: bool
    generado_en: Optional[str] = None
    fecha_dato: Optional[str] = None
    series: int = 0
    con_pronostico: int = 0
    error_modelo: Optional[float] = None
    error_ingenuo: Optional[float] = None
    cobertura: Optional[float] = None
    gana: int = 0
    empata: int = 0
    pierde: int = 0
    inusuales: list[FilaModelo] = []
    volatiles: list[FilaModelo] = []
    precision: list[FilaModelo] = []


class Informe(BaseModel):
    generado_en: str
    kpis: list[Kpi]
    metas: list[Meta]
    por_semana: list[SemanaInforme]
    retencion: list[Cohorte]
    frecuencia: list[Fila]
    dias_entre_visitas: Optional[float]
    embudo: list[Fila]
    por_dia: list[Fila]
    por_franja: list[Fila]
    funciones: list[Fila]
    productos_consultados: list[Fila]
    comunidad: list[Kpi]
    mejores_proveedores: list[Fila]
    datos: list[Kpi]
    actualizaciones: list[Actualizacion]
    mercado: Mercado
    modelos: ModelosIA = ModelosIA(entrenado=False)
    con_ejemplo: bool = False
    nota: str


# ---------------------------------------------------------------- acceso a datos
class InformesRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def eventos(self, con_ejemplo: bool = False) -> list[tuple[str, str, Optional[str], Any]]:
        filtro = "" if con_ejemplo else " WHERE cliente NOT LIKE :e"
        with self._engine.connect() as con:
            return [(f[0], f[1], f[2], f[3]) for f in con.execute(
                text(f"SELECT cliente, evento, detalle, creado_en FROM evento_uso{filtro} ORDER BY creado_en"),  # nosec B608: filtro fijo
                {"e": PREFIJO_CLIENTE_EJEMPLO + "%"})]

    def cuentas(self, con_ejemplo: bool = False) -> list[tuple[Any, Optional[str]]]:
        with self._engine.connect() as con:
            return [(f[0], f[1]) for f in con.execute(text("SELECT creado_en, nombre_restaurante FROM usuario WHERE correo NOT LIKE :d"),
                                                      {"d": "-" if con_ejemplo else PATRON_CORREO_DEMO})]

    def canastas_y_alertas(self, con_ejemplo: bool = False) -> tuple[Counter[str], Counter[str]]:
        """Cuántas cuentas tienen cada producto en su canasta y cuántas alertas activas hay por producto (sin saber de quién)."""
        p = {"d": "-" if con_ejemplo else PATRON_CORREO_DEMO}
        with self._engine.connect() as con:
            canastas = Counter({f[0]: int(f[1]) for f in con.execute(text(
                "SELECT c.producto, COUNT(DISTINCT c.usuario_id) FROM canasta_item c JOIN usuario u ON u.id = c.usuario_id "
                "WHERE u.correo NOT LIKE :d GROUP BY c.producto"), p)})
            alertas = Counter({f[0]: int(f[1]) for f in con.execute(text(
                "SELECT a.producto, COUNT(*) FROM alerta a JOIN usuario u ON u.id = a.usuario_id "
                "WHERE a.activa = 1 AND u.correo NOT LIKE :d GROUP BY a.producto"), p)})
        return canastas, alertas

    def fechas_mercado(self, patron: str) -> list[str]:
        sql = text("""SELECT DISTINCT ps.fecha FROM precio_semanal ps JOIN mercado me ON me.id = ps.mercado_id
                      WHERE me.nombre LIKE :p ORDER BY ps.fecha""")
        with self._engine.connect() as con:
            return [fecha_iso(f[0]) for f in con.execute(sql, {"p": patron})]

    def resumen_precios(self) -> tuple[Optional[str], int, int]:
        with self._engine.connect() as con:
            ultima, filas, productos = con.execute(text(
                "SELECT MAX(fecha), COUNT(*), COUNT(DISTINCT producto_id) FROM precio_semanal")).fetchone()
        return (fecha_iso(ultima) if ultima else None, int(filas or 0), int(productos or 0))


# ---------------------------------------------------------------- cálculo
def _a_colombia(valor: Any) -> datetime:
    if isinstance(valor, str):
        valor = datetime.fromisoformat(valor)
    return valor + UTC_COLOMBIA


def _lunes(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _pct(parte: float, total: float) -> Optional[float]:
    return round(parte / total * 100, 1) if total else None


def cobertura_semanas(fechas: list[str], anio: int) -> Optional[float]:
    """Semanas con dato / semanas esperadas entre la primera y la última del año (datos semanales)."""
    del_anio = sorted(date.fromisoformat(f) for f in fechas if f.startswith(str(anio)))
    if len(del_anio) < 2:
        return None
    esperadas = (del_anio[-1] - del_anio[0]).days // 7 + 1
    return round(len(del_anio) / esperadas * 100, 1)


class InformesService:
    def __init__(self, repo: InformesRepository, comunidad: ComunidadRepository, historial: Callable[[], list[dict[str, Any]]],
                 actualizando: Callable[[], bool], reloj: Callable[[], datetime], modelos: Optional[ModelosRepository] = None) -> None:
        self._modelos = modelos
        self._repo = repo
        self._comunidad = comunidad
        self._historial = historial
        self._actualizando = actualizando
        self._reloj = reloj

    def _modelos_ia(self) -> ModelosIA:
        filas = self._modelos.todos() if self._modelos else []
        if not filas:
            return ModelosIA(entrenado=False)
        etiqueta = {m.clave: m.etiqueta for m in MERCADOS.values()}
        modelos = [FilaModelo(producto=f["producto"], mercado=etiqueta.get(f["mercado"], f["mercado"]), modelo=f["modelo"],
                              error_modelo=f["error_modelo"], error_ingenuo=f["error_ingenuo"], cobertura=f["cobertura"],
                              veredicto=veredicto(f["error_modelo"], f["error_ingenuo"]), cambio_ultimo=f["cambio_ultimo"],
                              cambio_tipico=f["cambio_tipico"], z=f["z"], inusual=bool(f["inusual"]), pronostico=f["precio"],
                              inferior=f["inferior"], superior=f["superior"]) for f in filas]
        probadas = [{"error_modelo": m.error_modelo, "error_ingenuo": m.error_ingenuo} for m in modelos if m.error_modelo is not None]
        media = lambda v: round(sum(v) / len(v), 2) if v else None  # noqa: E731
        return ModelosIA(
            entrenado=True, generado_en=_texto_fecha(_a_colombia(max(f["generado_en"] for f in filas))), fecha_dato=_texto_fecha(max(f["fecha_dato"] for f in filas)),
            series=len(modelos), con_pronostico=len(probadas),
            error_modelo=media([p["error_modelo"] for p in probadas]), error_ingenuo=media([p["error_ingenuo"] for p in probadas]),
            cobertura=media([m.cobertura for m in modelos if m.cobertura is not None]), **comparar_con_ingenuo(probadas),
            inusuales=sorted((m for m in modelos if m.inusual), key=lambda m: -abs(m.z or 0)),
            volatiles=sorted((m for m in modelos if m.cambio_tipico is not None), key=lambda m: -(m.cambio_tipico or 0))[:15],
            precision=sorted((m for m in modelos if m.error_modelo is not None), key=lambda m: (m.error_modelo or 0) - (m.error_ingenuo or 0)))

    def generar(self, con_ejemplo: bool = False) -> Informe:
        ahora = _a_colombia(self._reloj())
        hoy = ahora.date()
        eventos = [(c, e, d, _a_colombia(t)) for c, e, d, t in self._repo.eventos(con_ejemplo)]

        # ---- por usuario (identificador anónimo)
        dias_por_cliente: dict[str, set[date]] = defaultdict(set)
        eventos_por_cliente: dict[str, set[str]] = defaultdict(set)
        primer_dia: dict[str, date] = {}
        for c, e, _d, t in eventos:
            dias_por_cliente[c].add(t.date())
            eventos_por_cliente[c].add(e)
            primer_dia.setdefault(c, t.date())
        semanas_por_cliente = {c: {_lunes(d) for d in ds} for c, ds in dias_por_cliente.items()}

        def activos_en(dias: int) -> set[str]:
            desde = hoy - timedelta(days=dias - 1)
            return {c for c, ds in dias_por_cliente.items() if any(d >= desde for d in ds)}

        act7, act30 = activos_en(7), activos_en(30)
        aperturas_7 = sum(1 for _c, e, _d, t in eventos if e == "abrir_app" and t.date() >= hoy - timedelta(days=6))
        nuevos_7 = sum(1 for d in primer_dia.values() if d >= hoy - timedelta(days=6))

        # ---- cuentas y comunidad
        cuentas = [(_a_colombia(t).date(), n) for t, n in self._repo.cuentas(con_ejemplo)]
        com = self._comunidad.metricas(con_ejemplo)
        fechas_opiniones = [_a_colombia(t).date() for t in com.pop("fechas_resenas")]

        # ---- por semana
        semanas = sorted({_lunes(t.date()) for _c, _e, _d, t in eventos} | {_lunes(d) for d, _ in cuentas}
                         | {_lunes(d) for d in fechas_opiniones})
        por_semana: list[SemanaInforme] = []
        for s in semanas:
            activos = {c for c, ss in semanas_por_cliente.items() if s in ss}
            nuevos = {c for c in activos if _lunes(primer_dia[c]) == s}
            por_semana.append(SemanaInforme(
                semana_desde=s.isoformat(), activos=len(activos), nuevos=len(nuevos), recurrentes=len(activos - nuevos),
                aperturas=sum(1 for _c, e, _d, t in eventos if e == "abrir_app" and _lunes(t.date()) == s),
                cuentas_nuevas=sum(1 for d, _ in cuentas if _lunes(d) == s),
                opiniones_nuevas=sum(1 for d in fechas_opiniones if _lunes(d) == s),
            ))

        # ---- retención por cohorte (semana en que empezó)
        cohortes: dict[date, set[str]] = defaultdict(set)
        for c, d in primer_dia.items():
            cohortes[_lunes(d)].add(c)
        semana_actual = _lunes(hoy)
        retencion: list[Cohorte] = []
        for s, miembros in sorted(cohortes.items()):
            valores: list[Optional[float]] = []
            for k in range(1, 5):
                objetivo = s + timedelta(weeks=k)
                valores.append(None if objetivo > semana_actual else
                               _pct(sum(1 for c in miembros if objetivo in semanas_por_cliente[c]), len(miembros)))
            retencion.append(Cohorte(semana_desde=s.isoformat(), usuarios=len(miembros), retencion=valores))
        con_base = [c for c in retencion if c.retencion[0] is not None]
        ret1 = (round(sum(c.retencion[0] * c.usuarios for c in con_base) / sum(c.usuarios for c in con_base), 1)   # type: ignore[operator]
                if con_base else None)

        # ---- frecuencia (últimos 30 días)
        desde30 = hoy - timedelta(days=29)
        dias30 = [len([d for d in dias_por_cliente[c] if d >= desde30]) for c in act30]
        cubetas = (("1 día", 1, 1), ("2 a 3 días", 2, 3), ("4 a 7 días", 4, 7), ("8 días o más", 8, 10_000))
        frecuencia = [Fila(etiqueta=et, valor=n, pct=_pct(n, len(dias30)))
                      for et, a, b in cubetas for n in [sum(1 for x in dias30 if a <= x <= b)]]
        brechas = [(b - a).days for ds in dias_por_cliente.values() for a, b in zip(sorted(ds), sorted(ds)[1:])]
        dias_entre = round(sum(brechas) / len(brechas), 1) if brechas else None

        # ---- embudo
        total = len(eventos_por_cliente)
        embudo = [Fila(etiqueta=et, valor=n, pct=_pct(n, total))
                  for et, evs in EMBUDO for n in [sum(1 for e in eventos_por_cliente.values() if e & evs)]]

        # ---- cuándo la usan (aperturas)
        aperturas = [t for _c, e, _d, t in eventos if e == "abrir_app"]
        por_dia_c = Counter(t.weekday() for t in aperturas)
        por_dia = [Fila(etiqueta=DIAS[i], valor=por_dia_c.get(i, 0), pct=_pct(por_dia_c.get(i, 0), len(aperturas))) for i in range(7)]
        por_franja = [Fila(etiqueta=et, valor=n, pct=_pct(n, len(aperturas)))
                      for et, a, b in FRANJAS for n in [sum(1 for t in aperturas if a <= t.hour < b)]]

        # ---- qué hacen
        conteo = Counter(e for _c, e, _d, _t in eventos)
        funciones = [Fila(etiqueta=ETIQUETAS_EVENTO.get(e, e), valor=n, pct=_pct(n, len(eventos))) for e, n in conteo.most_common()]
        productos = Counter(d for _c, e, d, _t in eventos if e in ("ver_historico", "agregar_insumo") and d)
        productos_consultados = [Fila(etiqueta=p, valor=n) for p, n in productos.most_common(10)]

        # ---- activación: armó una canasta de 5 o más insumos (meta del Anexo 8)
        activados = {c for c, e, d, _t in eventos if e == "completar_canasta" and (d or "").isdigit() and int(d) >= 5}
        abrieron = {c for c, e, _d, _t in eventos if e == "abrir_app"}

        # ---- datos del DANE
        ultima, filas, n_productos = self._repo.resumen_precios()
        fechas_may = self._repo.fechas_mercado(MERCADOS["mayorista"].patron)
        cobertura = cobertura_semanas(fechas_may, int(fechas_may[-1][:4])) if fechas_may else None
        historial = self._historial()
        ultima_ok = next((h for h in historial if h["estado"] == "ok"), None)

        restaurantes = sum(1 for _d, n in cuentas if n)
        metas = [
            Meta(indicador="Cobertura de datos del SIPSA (Central Mayorista, año en curso)", valor=cobertura, meta=95, unidad="%",
                 cumple=None if cobertura is None else cobertura >= 95, nota="Semanas con dato / semanas esperadas."),
            Meta(indicador="Restaurantes con cuenta (pilotos)", valor=restaurantes, meta=3, unidad="restaurantes",
                 cumple=restaurantes >= 3, nota="Cuentas que registraron el nombre de su restaurante."),
            Meta(indicador="Usuarios activos en los últimos 7 días", valor=len(act7), meta=3, unidad="usuarios",
                 cumple=len(act7) >= 3, nota="Uso semanal: al menos un acceso por semana por piloto."),
            Meta(indicador="Activación: arman una canasta de 5 o más insumos", valor=_pct(len(activados & abrieron), len(abrieron)),
                 meta=70, unidad="%", cumple=None if not abrieron else (_pct(len(activados & abrieron), len(abrieron)) or 0) >= 70,
                 nota="Sobre quienes abrieron la app (Anexo 8)."),
            Meta(indicador="Retención: vuelven la semana siguiente", valor=ret1, meta=60, unidad="%",
                 cumple=None if ret1 is None else ret1 >= 60, nota="Meta propuesta; promedio ponderado de las cohortes con una semana cumplida."),
            Meta(indicador="Opiniones publicadas en la comunidad", valor=com["resenas"], meta=10, unidad="opiniones",
                 cumple=com["resenas"] >= 10, nota="Meta propuesta para que la comunidad sea útil."),
        ]

        ranking = self._comunidad.ranking(con_ejemplo)
        mercado = calcular_mercado(self._repo, eventos, ranking, por_dia, por_franja, con_ejemplo)
        return Informe(
            generado_en=ahora.strftime("%Y-%m-%d %H:%M"),
            kpis=[
                Kpi(clave="usuarios", etiqueta="Usuarios únicos", valor=total, detalle="desde el inicio"),
                Kpi(clave="activos7", etiqueta="Activos (7 días)", valor=len(act7), detalle=f"{nuevos_7} nuevos"),
                Kpi(clave="activos30", etiqueta="Activos (30 días)", valor=len(act30)),
                Kpi(clave="adherencia", etiqueta="Adherencia (activos 7 d / 30 d)", valor=_pct(len(act7), len(act30)), detalle="%"),
                Kpi(clave="aperturas7", etiqueta="Aperturas (7 días)", valor=aperturas_7,
                    detalle=f"{round(aperturas_7 / len(act7), 1) if act7 else 0} por usuario activo"),
                Kpi(clave="cuentas", etiqueta="Cuentas registradas", valor=len(cuentas),
                    detalle=f"{sum(1 for d, _ in cuentas if d >= desde30)} en los últimos 30 días"),
                Kpi(clave="opiniones", etiqueta="Opiniones de proveedores", valor=com["resenas"], detalle=f"{com['proveedores']} proveedores"),
            ],
            metas=metas, por_semana=por_semana, retencion=retencion, frecuencia=frecuencia, dias_entre_visitas=dias_entre,
            embudo=embudo, por_dia=por_dia, por_franja=por_franja, funciones=funciones, productos_consultados=productos_consultados,
            comunidad=[
                Kpi(clave="proveedores", etiqueta="Proveedores en la comunidad", valor=com["proveedores"]),
                Kpi(clave="resenas", etiqueta="Opiniones visibles", valor=com["resenas"]),
                Kpi(clave="promedio", etiqueta="Calificación promedio", valor=com["promedio"], detalle="de 5 estrellas"),
                Kpi(clave="autores", etiqueta="Restaurantes que opinan", valor=com["restaurantes_que_opinan"]),
                Kpi(clave="reportadas", etiqueta="Opiniones con reportes", valor=com["con_reportes"], detalle=f"{com['ocultas']} ocultas"),
            ] + ([Kpi(clave="demo", etiqueta="Datos de ejemplo (no cuentan en las cifras)", valor=com.get("demo_resenas", 0),
                      detalle=f"opiniones · {com.get('demo_proveedores', 0)} proveedores de ejemplo")] if com.get("demo_resenas") or com.get("demo_proveedores") else []),
            mejores_proveedores=[Fila(etiqueta=f"{p['nombre']} ({p['n']} opiniones)", valor=round(float(p["promedio"]), 1))
                                 for p in ranking[:5] if p["promedio"] is not None],
            datos=[
                Kpi(clave="ultima_semana", etiqueta="Última semana con precios", valor=None, detalle=ultima or "sin datos"),
                Kpi(clave="filas", etiqueta="Registros de precios", valor=filas, detalle=f"{n_productos} productos"),
                Kpi(clave="cobertura", etiqueta="Cobertura del año (Central Mayorista)", valor=cobertura, detalle="%"),
                Kpi(clave="ultima_actualizacion", etiqueta="Última consulta exitosa al DANE", valor=None,
                    detalle=(str(_a_colombia(ultima_ok["terminada_en"]))[:16] if ultima_ok and ultima_ok["terminada_en"] else "ninguna todavía")
                    + (" · actualizando ahora" if self._actualizando() else "")),
            ],
            actualizaciones=[Actualizacion(origen=h["origen"], iniciada_en=str(_a_colombia(h["iniciada_en"]))[:16], estado=h["estado"],
                                           filas=h["filas"], ultima_fecha=fecha_iso(h["ultima_fecha"]) if h["ultima_fecha"] else None,
                                           semanas_nuevas=h["semanas_nuevas"], mensaje=h["mensaje"]) for h in historial],
            mercado=mercado, modelos=self._modelos_ia(), con_ejemplo=con_ejemplo,
            nota="Horas en Colombia (UTC-5). Usuarios = navegadores con un identificador aleatorio: no se sabe quién es cada persona. "
                 "Una persona que usa dos dispositivos cuenta como dos usuarios.",
        )


# ---------------------------------------------------------------- inteligencia de mercado
#: Categoría de alimento (SIPSA) → categoría de proveedor de la comunidad.
ALIMENTO_A_PROVEEDOR: dict[str, str] = {
    "verduras": "frutas_verduras", "frutas": "frutas_verduras", "tuberculos": "tuberculos", "granos": "granos_abarrotes",
    "despensa": "granos_abarrotes", "carnes": "carnes", "pollo_huevos": "pollo_huevos", "pescados": "pescado",
    "lacteos": "lacteos", "otros": "otros",
}
CRITERIOS_TOP = {"economicos": "Más económicos", "bajaron": "Los que más bajaron", "subieron": "Los que más subieron"}


#: Promedio bayesiano: cada proveedor arranca con PESO_PREVIO opiniones «neutrales» de PROMEDIO_PREVIO estrellas.
PESO_PREVIO, PROMEDIO_PREVIO = 5, 3.8


def puntaje_bayesiano(promedio: Optional[float], n: int) -> Optional[float]:
    if promedio is None or not n:
        return None
    return round((n * promedio + PESO_PREVIO * PROMEDIO_PREVIO) / (n + PESO_PREVIO), 2)


def sello_proveedor(promedio: Optional[float], n: int) -> str:
    """Lectura rápida para decidir: a quién destacar, a quién vigilar y de quién aún no se sabe."""
    if promedio is None or n < 3:
        return "Pocas opiniones"
    if promedio >= 4.5 and n >= 5:
        return "Destacado"
    if promedio >= 4.0:
        return "Recomendado"
    if promedio < 3.0:
        return "En observación"
    return "Regular"


def calcular_mercado(repo: InformesRepository, eventos: list[tuple[str, str, Optional[str], datetime]], ranking: list[dict[str, Any]],
             por_dia: list[Fila], por_franja: list[Fila], con_ejemplo: bool) -> Mercado:
    # ---- proveedores
    proveedores: list[FilaProveedor] = []
    filas = []
    for p in ranking:
        n = int(p["n"] or 0)
        prom = round(float(p["promedio"]), 2) if p["promedio"] is not None else None
        filas.append((puntaje_bayesiano(prom, n), n, prom, p))
    filas.sort(key=lambda x: (x[0] is None, -(x[0] or 0), -x[1], x[3]["nombre"]))
    for i, (puntaje, n, prom, p) in enumerate(filas, start=1):
        proveedores.append(FilaProveedor(
            posicion=i, nombre=p["nombre"], puntaje=puntaje, categoria=CATEGORIAS_PROVEEDOR.get(p["categoria"], "Otros"), zona=p["zona"] or "Sin zona",
            promedio=prom, opiniones=n, pct_cinco=_pct(int(p["cinco"] or 0), n), pct_bajas=_pct(int(p["bajas"] or 0), n),
            sello=sello_proveedor(prom, n), ejemplo=bool(p["ejemplo"])))

    # ---- demanda de productos
    consultas = Counter(d for _c, e, d, _t in eventos if e == "ver_historico" and d)
    agregados = Counter(d for _c, e, d, _t in eventos if e == "agregar_insumo" and d)
    canastas, alertas = repo.canastas_y_alertas(con_ejemplo)
    productos = set(consultas) | set(agregados) | set(canastas) | set(alertas)
    demanda = sorted((FilaDemanda(producto=x, categoria=CATEGORIAS_ALIMENTO.get(categoria_de(x), "Otros"), consultas=consultas[x],
                                  canastas=canastas[x], agregados=agregados[x], alertas=alertas[x],
                                  interes=consultas[x] + agregados[x] + 2 * canastas[x] + 3 * alertas[x]) for x in productos),
                     key=lambda f: (-f.interes, f.producto))

    # ---- categorías: interés vs. oferta de proveedores
    interes_cat: Counter[str] = Counter()
    for f in demanda:
        interes_cat[ALIMENTO_A_PROVEEDOR[categoria_de(f.producto)]] += f.interes
    vistas_top: Counter[str] = Counter()
    criterios: Counter[str] = Counter()
    for _c, e, d, _t in eventos:
        if e == "ver_top" and d:
            criterio, _, cat = d.partition(":")
            criterios[CRITERIOS_TOP.get(criterio, criterio)] += 1
            if cat:
                vistas_top[ALIMENTO_A_PROVEEDOR.get(cat, "otros")] += 1
    total_interes = sum(interes_cat.values())
    media = total_interes / max(1, len([v for v in interes_cat.values() if v]))
    categorias: list[FilaCategoria] = []
    for clave, etiqueta in CATEGORIAS_PROVEEDOR.items():
        del_cat = [p for p in proveedores if p.categoria == etiqueta]
        n_op = sum(p.opiniones for p in del_cat)
        prom = round(sum((p.promedio or 0) * p.opiniones for p in del_cat) / n_op, 2) if n_op else None
        bien = [p for p in del_cat if p.sello in ("Destacado", "Recomendado")]
        interes = interes_cat[clave]
        if not interes and not del_cat:
            continue
        if interes >= media and (len(bien) < 2 or (prom is not None and prom < 3.8)):
            lectura = "Oportunidad: mucha demanda y oferta mejorable (pocos bien calificados o promedio bajo). Atraer mejores proveedores."
        elif interes >= media:
            lectura = "Demanda alta y bien atendida: buen espacio para pauta de proveedores destacados."
        elif del_cat and prom is not None and prom < 3.5:
            lectura = "Calidad baja: revisar opiniones y buscar alternativas."
        else:
            lectura = "Demanda moderada: mantener y observar."
        categorias.append(FilaCategoria(categoria=etiqueta, interes=interes, pct_interes=_pct(interes, total_interes),
                                        vistas_top=vistas_top[clave], proveedores=len(del_cat), opiniones=n_op, promedio=prom, lectura=lectura))
    categorias.sort(key=lambda f: -f.interes)

    # ---- zonas
    zonas_d: dict[str, list[FilaProveedor]] = defaultdict(list)
    for p in proveedores:
        zonas_d[p.zona].append(p)
    zonas = sorted((FilaZona(zona=z, proveedores=len(ps), opiniones=sum(p.opiniones for p in ps),
                             promedio=(round(sum((p.promedio or 0) * p.opiniones for p in ps) / sum(p.opiniones for p in ps), 2)
                                       if sum(p.opiniones for p in ps) else None)) for z, ps in zonas_d.items()),
                   key=lambda f: (-f.proveedores, -f.opiniones))

    # ---- hallazgos en lenguaje de decisión
    hallazgos: list[str] = []
    if demanda:
        top3 = ", ".join(f.producto for f in demanda[:3])
        hallazgos.append(f"Productos con más interés: {top3}. Son los primeros candidatos para contenido, alertas y pauta.")
    con_alerta = sorted((f for f in demanda if f.alertas), key=lambda f: -f.alertas)
    if con_alerta:
        hallazgos.append(f"Mayor sensibilidad al precio: {con_alerta[0].producto} ({con_alerta[0].alertas} alertas activas). "
                         "Un aviso de precio bajo en este producto tiene público asegurado.")
    oportunidades = [c for c in categorias if c.lectura.startswith("Oportunidad")]
    if oportunidades:
        hallazgos.append("Oportunidad comercial: " + ", ".join(c.categoria for c in oportunidades)
                         + " — hay demanda y la oferta calificada es mejorable.")
    destacados = [p for p in proveedores if p.sello == "Destacado"]
    if destacados:
        hallazgos.append(f"{len(destacados)} proveedores destacados (4,5★ o más con 5+ opiniones): candidatos a aliados o a un plan de pauta.")
        hallazgos.append(f"Mejor posicionado: {proveedores[0].nombre} ({proveedores[0].categoria}, {proveedores[0].puntaje} puntos).")
    vigilar = [p for p in proveedores if p.sello == "En observación"]
    if vigilar:
        hallazgos.append(f"{len(vigilar)} proveedor(es) en observación (menos de 3★): revisar antes de recomendarlos.")
    if zonas and proveedores:
        z = zonas[0]
        hallazgos.append(f"La oferta se concentra en {z.zona} ({z.proveedores} de {len(proveedores)} proveedores).")
    if por_dia and sum(f.valor for f in por_dia):
        d = max(por_dia, key=lambda f: f.valor)
        fr = max(por_franja, key=lambda f: f.valor)
        hallazgos.append(f"Más uso el {d.etiqueta.lower()} y en la franja {fr.etiqueta.lower()}: el mejor momento para publicar o pautar.")
    if criterios:
        c, n = criterios.most_common(1)[0]
        hallazgos.append(f"En el Top 10 lo más buscado es «{c}» ({n} consultas).")
    return Mercado(hallazgos=hallazgos, proveedores=proveedores, demanda=demanda[:30], categorias=categorias, zonas=zonas,
                   criterios_top=[Fila(etiqueta=k, valor=v, pct=_pct(v, sum(criterios.values()))) for k, v in criterios.most_common()])



def _texto_fecha(v: Any) -> str:
    return v.isoformat(sep=" ", timespec="minutes")[:16] if isinstance(v, datetime) else str(v)[:16]

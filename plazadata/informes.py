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
from .domain import MERCADOS, PATRON_CORREO_DEMO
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
    nota: str


# ---------------------------------------------------------------- acceso a datos
class InformesRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def eventos(self) -> list[tuple[str, str, Optional[str], Any]]:
        with self._engine.connect() as con:
            return [(f[0], f[1], f[2], f[3]) for f in con.execute(
                text("SELECT cliente, evento, detalle, creado_en FROM evento_uso ORDER BY creado_en"))]

    def cuentas(self) -> list[tuple[Any, Optional[str]]]:
        with self._engine.connect() as con:
            return [(f[0], f[1]) for f in con.execute(text("SELECT creado_en, nombre_restaurante FROM usuario WHERE correo NOT LIKE :d"), {"d": PATRON_CORREO_DEMO})]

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
                 actualizando: Callable[[], bool], reloj: Callable[[], datetime]) -> None:
        self._repo = repo
        self._comunidad = comunidad
        self._historial = historial
        self._actualizando = actualizando
        self._reloj = reloj

    def generar(self) -> Informe:
        ahora = _a_colombia(self._reloj())
        hoy = ahora.date()
        eventos = [(c, e, d, _a_colombia(t)) for c, e, d, t in self._repo.eventos()]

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
        cuentas = [(_a_colombia(t).date(), n) for t, n in self._repo.cuentas()]
        com = self._comunidad.metricas()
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

        mejores = self._comunidad.listar("", None, "mejor", 5)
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
                                 for p in mejores if p["promedio"] is not None],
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
            nota="Horas en Colombia (UTC-5). Usuarios = navegadores con un identificador aleatorio: no se sabe quién es cada persona. "
                 "Una persona que usa dos dispositivos cuenta como dos usuarios.",
        )

"""Modelos de inteligencia artificial sobre los precios del DANE: pronóstico y detección de variaciones inusuales.

Dos técnicas, ambas sobre la serie semanal de cada producto en cada mercado:

1. **Pronóstico** con modelos de suavizamiento exponencial (ETS, librería statsmodels). Para cada serie se prueban dos
   modelos (nivel simple y tendencia amortiguada) y se elige el de menor AICc: selección automática de modelo.
   Se trabaja con el logaritmo del precio para que el rango de confianza nunca dé precios negativos.
   La precisión se comprueba con *backtesting*: se pronostican las últimas 8 semanas como si no se conocieran y se
   compara el error con el método ingenuo («la próxima semana cuesta lo mismo que esta»), y se mide la cobertura: en
   cuántas de esas semanas el precio real cayó dentro del rango del 80 %. Hallazgo: a una semana, los precios mayoristas
   se comportan casi como una caminata aleatoria y el método ingenuo es difícil de superar; por eso lo que más aporta el
   modelo es el rango probable, y la app dice con honestidad en qué productos el modelo gana y en cuáles no.

2. **Detección de anomalías** con la puntuación z robusta (Iglewicz y Hoaglin): la variación de esta semana se compara
   con la mediana y la desviación absoluta mediana (MAD) de las variaciones pasadas del mismo producto. Un 8 % puede ser
   normal en el tomate y rarísimo en el arroz.

El entrenamiento corre fuera de la nube (``entrenar_modelos.py``, junto con la actualización semanal del DANE) y guarda
los resultados en dos tablas; la app solo los lee, así que no consume memoria en Render. statsmodels solo se necesita
para entrenar (requirements-modelos.txt).
"""
from __future__ import annotations

import math
import statistics
import warnings
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, Optional, Sequence

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine

from .domain import MERCADOS

HORIZONTE = 4                 # semanas que se pronostican
SEMANAS_PRUEBA = 8            # semanas del backtesting
MIN_SEMANAS = 16              # historia mínima para entrenar
MAX_SEMANAS = 104             # historia máxima que se usa
NIVEL_CONFIANZA = 0.80        # rango del pronóstico
Z_INUSUAL = 3.5               # umbral clásico de la puntuación z robusta
MIN_CAMBIO_INUSUAL = 5.0      # y además, al menos un 5 % (evita marcar cambios mínimos en productos muy estables)
MIN_CAMBIOS_HISTORIA = 10     # variaciones pasadas mínimas para juzgar si una es inusual


# ---------------------------------------------------------------- 2. variaciones inusuales (sin librerías externas)
@dataclass(frozen=True)
class Senal:
    cambio_ultimo: Optional[float]   # % de la última semana frente a la anterior
    cambio_tipico: Optional[float]   # mediana de |cambio semanal| en la historia (lo «normal» para ese producto)
    z: Optional[float]               # puntuación z robusta del último cambio
    inusual: bool


def cambios_pct(precios: Sequence[float]) -> list[float]:
    return [100.0 * (b - a) / a for a, b in zip(precios, precios[1:]) if a]


def senal_volatilidad(precios: Sequence[float]) -> Senal:
    """Compara la última variación semanal con las anteriores del mismo producto (puntuación z robusta)."""
    cambios = cambios_pct(precios)
    if not cambios:
        return Senal(None, None, None, False)
    ultimo, historia = cambios[-1], cambios[:-1]
    if len(historia) < MIN_CAMBIOS_HISTORIA:
        return Senal(round(ultimo, 2), None, None, False)
    mediana = statistics.median(historia)
    mad = statistics.median(abs(c - mediana) for c in historia)
    if mad == 0:
        mad = statistics.fmean(abs(c - mediana) for c in historia) or 1e-9
    z = 0.6745 * (ultimo - mediana) / mad
    tipico = statistics.median(abs(c) for c in historia)
    return Senal(round(ultimo, 2), round(tipico, 2), round(z, 2), abs(z) >= Z_INUSUAL and abs(ultimo) >= MIN_CAMBIO_INUSUAL)


# ---------------------------------------------------------------- 1. pronóstico (statsmodels, solo al entrenar)
@dataclass(frozen=True)
class Pronostico:
    modelo: str
    fechas: list[date]
    precio: list[float]
    inferior: list[float]
    superior: list[float]
    error_modelo: Optional[float]    # MAPE % del backtesting a una semana
    error_ingenuo: Optional[float]   # MAPE % del método ingenuo en las mismas semanas
    cobertura: Optional[float]       # % de semanas de prueba en que el precio real cayó dentro del rango del 80 %
    pruebas: int


MODELOS = {"nivel": {"trend": None}, "tendencia amortiguada": {"trend": "add", "damped_trend": True}}


def _ajustar(log_y: Any, spec: dict[str, Any]) -> Any:
    from statsmodels.tsa.exponential_smoothing.ets import ETSModel
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ETSModel(log_y, error="add", **spec).fit(disp=False)


def preparar_serie(fechas: Sequence[date], precios: Sequence[float]) -> Any:
    """Serie semanal regular (viernes) con frecuencia fija; los huecos de hasta 3 semanas se interpolan."""
    import pandas as pd
    s = pd.Series(list(precios), index=pd.to_datetime(list(fechas)), dtype=float).sort_index()
    s = s.resample("W-FRI").last().interpolate(limit=3, limit_area="inside")
    huecos = [i for i, v in enumerate(s.isna()) if v]
    if huecos:                       # hueco largo: se usa solo el tramo continuo más reciente
        s = s.iloc[huecos[-1] + 1:]
    return s.iloc[-MAX_SEMANAS:]


def pronosticar(fechas: Sequence[date], precios: Sequence[float]) -> Optional[Pronostico]:
    import numpy as np
    s = preparar_serie(fechas, precios)
    if len(s) < MIN_SEMANAS or (s <= 0).any():
        return None
    y = np.log(s)                      # serie de pandas con frecuencia semanal
    # selección automática del modelo por AICc
    ajustes = {nombre: _ajustar(y, spec) for nombre, spec in MODELOS.items()}
    nombre = min(ajustes, key=lambda n: ajustes[n].aicc if math.isfinite(ajustes[n].aicc) else math.inf)
    ajuste = ajustes[nombre]
    pred = ajuste.get_prediction(start=len(y), end=len(y) + HORIZONTE - 1).summary_frame(alpha=1 - NIVEL_CONFIANZA)
    fechas_f = [(s.index[-1] + (i + 1) * s.index.freq).date() for i in range(HORIZONTE)]
    # backtesting a una semana: ¿le gana al método ingenuo?
    errores, ingenuos, dentro = [], [], []
    for k in range(SEMANAS_PRUEBA, 0, -1):
        entreno, real = y.iloc[:-k], float(s.iloc[-k])
        if len(entreno) < MIN_SEMANAS - 4:
            continue
        uno = _ajustar(entreno, MODELOS[nombre]).get_prediction(start=len(entreno), end=len(entreno)).summary_frame(alpha=1 - NIVEL_CONFIANZA)
        estimado = math.exp(float(uno["mean"].iloc[0]))
        errores.append(abs(estimado - real) / real)
        dentro.append(1.0 if math.exp(float(uno["pi_lower"].iloc[0])) <= real <= math.exp(float(uno["pi_upper"].iloc[0])) else 0.0)
        ingenuos.append(abs(math.exp(float(entreno.iloc[-1])) - real) / real)
    redondo = lambda v: round(100 * statistics.fmean(v), 2) if v else None  # noqa: E731
    return Pronostico(
        modelo=f"ETS ({nombre})", fechas=fechas_f,
        precio=[round(math.exp(v), 1) for v in pred["mean"]],
        inferior=[round(math.exp(v), 1) for v in pred["pi_lower"]],
        superior=[round(math.exp(v), 1) for v in pred["pi_upper"]],
        error_modelo=redondo(errores), error_ingenuo=redondo(ingenuos), cobertura=redondo(dentro), pruebas=len(errores))


TOLERANCIA_EMPATE = 0.1      # puntos porcentuales de MAPE


def comparar_con_ingenuo(filas: Sequence[dict[str, Any]]) -> dict[str, int]:
    """Cuántas series gana, empata o pierde el modelo frente al método ingenuo (empate: diferencia ≤ 0,1 puntos)."""
    gana = sum(1 for m in filas if m["error_modelo"] < m["error_ingenuo"] - TOLERANCIA_EMPATE)
    pierde = sum(1 for m in filas if m["error_modelo"] > m["error_ingenuo"] + TOLERANCIA_EMPATE)
    return {"gana": gana, "empata": len(filas) - gana - pierde, "pierde": pierde}


def veredicto(error_modelo: Optional[float], error_ingenuo: Optional[float]) -> str:
    if error_modelo is None or error_ingenuo is None:
        return "sin_prueba"
    if error_modelo < error_ingenuo - TOLERANCIA_EMPATE:
        return "gana"
    if error_modelo > error_ingenuo + TOLERANCIA_EMPATE:
        return "pierde"
    return "empata"


# ---------------------------------------------------------------- entrenamiento de todas las series
def _series(engine: Engine) -> dict[tuple[str, str], tuple[list[date], list[float]]]:
    sql = text("""SELECT p.nombre, me.nombre, ps.fecha, ps.precio_promedio
                  FROM precio_semanal ps JOIN producto p ON p.id = ps.producto_id JOIN mercado me ON me.id = ps.mercado_id
                  ORDER BY p.nombre, me.nombre, ps.fecha""")
    claves = {m.patron.strip("%"): m.clave for m in MERCADOS.values()}
    salida: dict[tuple[str, str], tuple[list[date], list[float]]] = {}
    with engine.connect() as con:
        for producto, mercado, fecha, precio in con.execute(sql):
            clave = next((c for etiqueta, c in claves.items() if etiqueta in mercado), None)
            if clave is None:
                continue
            f = fecha if isinstance(fecha, date) else date.fromisoformat(str(fecha)[:10])
            fs, ps = salida.setdefault((producto, clave), ([], []))
            fs.append(f)
            ps.append(float(precio))
    return salida


def entrenar(engine: Engine, reloj: Callable[[], datetime], avance: Optional[Callable[[int, int], None]] = None) -> dict[str, Any]:
    """Entrena todas las series y reemplaza los resultados guardados en una sola transacción."""
    series = _series(engine)
    ultima: dict[str, date] = {}
    for (_p, m), (fs, _) in series.items():
        ultima[m] = max(ultima.get(m, fs[-1]), fs[-1])
    ahora = reloj()
    modelos, pronosticos = [], []
    for i, ((producto, mercado), (fs, ps)) in enumerate(series.items(), start=1):
        if avance:
            avance(i, len(series))
        if (ultima[mercado] - fs[-1]).days > 14:      # producto que el DANE dejó de publicar
            continue
        senal = senal_volatilidad(ps)
        pr = pronosticar(fs, ps)
        modelos.append({"producto": producto, "mercado": mercado, "fecha_dato": fs[-1], "modelo": pr.modelo if pr else None,
                        "error_modelo": pr.error_modelo if pr else None, "error_ingenuo": pr.error_ingenuo if pr else None,
                        "cobertura": pr.cobertura if pr else None, "pruebas": pr.pruebas if pr else 0, "cambio_ultimo": senal.cambio_ultimo, "cambio_tipico": senal.cambio_tipico,
                        "z": senal.z, "inusual": 1 if senal.inusual else 0, "generado_en": ahora})
        if pr:
            pronosticos += [{"producto": producto, "mercado": mercado, "horizonte": h + 1, "fecha": pr.fechas[h], "precio": pr.precio[h],
                             "inferior": pr.inferior[h], "superior": pr.superior[h]} for h in range(HORIZONTE)]
    with engine.begin() as con:
        con.execute(text("DELETE FROM pronostico_precio"))
        con.execute(text("DELETE FROM modelo_precio"))
        if modelos:
            con.execute(text("""INSERT INTO modelo_precio (producto, mercado, fecha_dato, modelo, error_modelo, error_ingenuo, cobertura, pruebas,
                                cambio_ultimo, cambio_tipico, z, inusual, generado_en)
                                VALUES (:producto, :mercado, :fecha_dato, :modelo, :error_modelo, :error_ingenuo, :cobertura, :pruebas,
                                :cambio_ultimo, :cambio_tipico, :z, :inusual, :generado_en)"""), modelos)
        if pronosticos:
            con.execute(text("""INSERT INTO pronostico_precio (producto, mercado, horizonte, fecha, precio, inferior, superior)
                                VALUES (:producto, :mercado, :horizonte, :fecha, :precio, :inferior, :superior)"""), pronosticos)
    con_pron = [m for m in modelos if m["error_modelo"] is not None]
    return {"series": len(modelos), "con_pronostico": len(con_pron), **comparar_con_ingenuo(con_pron),
            "error_modelo": round(statistics.fmean(m["error_modelo"] for m in con_pron), 2) if con_pron else None,
            "error_ingenuo": round(statistics.fmean(m["error_ingenuo"] for m in con_pron), 2) if con_pron else None,
            "cobertura": round(statistics.fmean(m["cobertura"] for m in con_pron), 1) if con_pron else None,
            "inusuales": sum(m["inusual"] for m in modelos)}


# ---------------------------------------------------------------- lectura desde la app
def _iso(v: Any) -> str:
    return v.isoformat()[:10] if hasattr(v, "isoformat") else str(v)[:10]


class ModelosRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def senales(self, productos: Sequence[str], mercado: str) -> dict[str, dict[str, Any]]:
        if not productos:
            return {}
        sql = text("SELECT producto, fecha_dato, cambio_tipico, z, inusual FROM modelo_precio WHERE mercado = :m AND producto IN :p"
                   ).bindparams(bindparam("p", expanding=True))
        with self._engine.connect() as con:
            return {f[0]: {"fecha": _iso(f[1]), "cambio_tipico": f[2], "z": f[3], "inusual": bool(f[4])}
                    for f in con.execute(sql, {"m": mercado, "p": list(productos)})}

    def pronostico(self, producto: str, mercado: str) -> Optional[dict[str, Any]]:
        with self._engine.connect() as con:
            m = con.execute(text("SELECT modelo, error_modelo, error_ingenuo, pruebas, fecha_dato, generado_en, cambio_tipico, z, inusual, cobertura "
                                 "FROM modelo_precio WHERE producto = :p AND mercado = :m"), {"p": producto, "m": mercado}).first()
            if m is None or m[0] is None:
                return None
            puntos = con.execute(text("SELECT fecha, precio, inferior, superior FROM pronostico_precio WHERE producto = :p AND mercado = :m "
                                      "ORDER BY horizonte"), {"p": producto, "m": mercado}).fetchall()
        return {"modelo": m[0], "error_modelo": m[1], "error_ingenuo": m[2], "pruebas": m[3], "fecha_dato": _iso(m[4]),
                "generado_en": _iso(m[5]), "cambio_tipico": m[6], "z": m[7], "inusual": bool(m[8]), "cobertura": m[9],
                "veredicto": veredicto(m[1], m[2]),
                "puntos": [{"fecha": _iso(f[0]), "precio": float(f[1]), "inferior": float(f[2]), "superior": float(f[3])} for f in puntos]}

    def todos(self) -> list[dict[str, Any]]:
        sql = text("""SELECT mo.producto, mo.mercado, mo.fecha_dato, mo.modelo, mo.error_modelo, mo.error_ingenuo, mo.cobertura, mo.pruebas,
                             mo.cambio_ultimo, mo.cambio_tipico, mo.z, mo.inusual, mo.generado_en, pr.precio, pr.inferior, pr.superior
                      FROM modelo_precio mo LEFT JOIN pronostico_precio pr
                           ON pr.producto = mo.producto AND pr.mercado = mo.mercado AND pr.horizonte = 1
                      ORDER BY mo.producto, mo.mercado""")
        with self._engine.connect() as con:
            return [dict(f) for f in con.execute(sql).mappings()]

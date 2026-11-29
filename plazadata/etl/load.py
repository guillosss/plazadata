"""Carga idempotente a la base: repetirla actualiza las filas existentes y no las duplica."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as insert_postgresql
from sqlalchemy.dialects.sqlite import insert as insert_sqlite
from sqlalchemy.engine import Engine

from ..db import inicializar_esquema, mercado, precio_semanal, producto

TAMANO_LOTE = 1000     # filas por sentencia: contra una base remota, cada viaje de red cuenta

log = logging.getLogger("plazadata.etl")

def _upsert(engine: Engine, lote: list[dict]):
    """Una sola sentencia INSERT ... VALUES (...), (...), ... ON CONFLICT DO UPDATE para todo el lote.

    Contra una base remota cada sentencia es un viaje de red: enviar las filas por lotes pasa de ~17.000 viajes a ~20.
    Los valores van como parámetros enlazados (sin concatenar texto), igual que antes.
    """
    insertar = insert_postgresql if engine.dialect.name == "postgresql" else insert_sqlite
    ins = insertar(precio_semanal).values(lote)
    return ins.on_conflict_do_update(
        index_elements=[precio_semanal.c.fecha, precio_semanal.c.producto_id, precio_semanal.c.mercado_id],
        set_={"precio_promedio": ins.excluded.precio_promedio, "precio_minimo": ins.excluded.precio_minimo,
              "precio_maximo": ins.excluded.precio_maximo, "cargado_en": ins.excluded.cargado_en},
    )


def cargar(engine: Engine, df: pd.DataFrame, origen: str = "DANE-SIPSA") -> int:
    """Inserta o actualiza los precios en una sola transacción (todo o nada). Devuelve las filas cargadas."""
    inicializar_esquema(engine)
    if df.empty:
        return 0
    ahora = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as con:
        insertar = insert_postgresql if engine.dialect.name == "postgresql" else insert_sqlite
        for tabla, columna in ((mercado, "FUENTE"), (producto, "ARTÍCULO")):     # una sentencia por tabla, no una por nombre
            nombres = [{"nombre": str(n)} for n in df[columna].unique()]
            con.execute(insertar(tabla).values(nombres).on_conflict_do_nothing(index_elements=[tabla.c.nombre]))
        mercados = {f[1]: f[0] for f in con.execute(text("SELECT id, nombre FROM mercado"))}
        productos = {f[1]: f[0] for f in con.execute(text("SELECT id, nombre FROM producto"))}
        filas = [{"fecha": r.FECHA.date(), "producto_id": productos[r.ARTÍCULO], "mercado_id": mercados[r.FUENTE],
                  "precio_promedio": float(r.PROMEDIO), "precio_minimo": float(r.MÍNIMO), "precio_maximo": float(r.MÁXIMO),
                  "fuente": origen, "cargado_en": ahora} for r in df.itertuples()]
        for i in range(0, len(filas), TAMANO_LOTE):
            con.execute(_upsert(engine, filas[i:i + TAMANO_LOTE]))
    log.info("etl_cargado", extra={"filas": len(filas)})
    return len(filas)

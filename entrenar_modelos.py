"""Entrena los modelos de IA de PlazaData: pronóstico de precios (ETS) y variaciones inusuales (puntuación z robusta).

Uso:
    python -m pip install -r requirements-modelos.txt
    python entrenar_modelos.py

Lee los precios de la base indicada en DATABASE_URL, entrena una serie por producto y mercado, comprueba la precisión
con las últimas 8 semanas (backtesting) y guarda los resultados en las tablas modelo_precio y pronostico_precio.
Es seguro repetirlo: reemplaza los resultados anteriores. Lo ejecuta actualizar_render.bat después de cada actualización.
"""
from __future__ import annotations

import sys
import time

from plazadata.config import Settings
from plazadata.db import crear_motor, inicializar_esquema
from plazadata.modelos import SEMANAS_PRUEBA, entrenar
from plazadata.services import ahora_utc


def main() -> int:
    try:
        import statsmodels  # noqa: F401
    except ImportError:
        print("Falta statsmodels. Instálalo con:  python -m pip install -r requirements-modelos.txt")
        return 1
    motor = crear_motor(Settings.from_env().database_url)
    inicializar_esquema(motor)
    inicio = time.monotonic()

    def avance(i: int, n: int) -> None:
        if i == 1 or i % 25 == 0 or i == n:
            print(f"  entrenando serie {i} de {n}…", flush=True)

    r = entrenar(motor, ahora_utc, avance)
    print(f"Listo en {time.monotonic() - inicio:.0f} s: {r['series']} series analizadas, {r['con_pronostico']} con pronóstico.")
    if r["con_pronostico"]:
        print(f"Backtesting ({SEMANAS_PRUEBA} semanas, a una semana): error medio del modelo {r['error_modelo']} % "
              f"vs. {r['error_ingenuo']} % del método ingenuo. El modelo gana en {r['gana']}, empata en {r['empata']} "
              f"y pierde en {r['pierde']} de {r['con_pronostico']} series.")
        print(f"Cobertura del rango del 80 %: el precio real cayó dentro del rango en el {r['cobertura']} % de las semanas de prueba.")
    print(f"Variaciones inusuales en la última semana: {r['inusuales']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

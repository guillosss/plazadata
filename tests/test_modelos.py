"""Modelos de IA: variaciones inusuales (sin librerías externas) y pronóstico ETS (requiere statsmodels)."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import text

from plazadata.db import crear_motor, inicializar_esquema
from plazadata.modelos import (HORIZONTE, ModelosRepository, comparar_con_ingenuo, entrenar, preparar_serie, senal_volatilidad,
                               veredicto)


def _serie(n: int = 40, base: float = 2000.0, ruido: float = 0.02, semilla: int = 1) -> list[float]:
    rnd = random.Random(semilla)
    precios, p = [], base
    for _ in range(n):
        p *= 1 + rnd.uniform(-ruido, ruido)
        precios.append(round(p, 1))
    return precios


def _fechas(n: int, fin: date = date(2026, 11, 6)) -> list[date]:
    return [fin - timedelta(weeks=n - 1 - i) for i in range(n)]


# ---------------------------------------------------------------- variaciones inusuales
def test_salto_atipico_es_inusual():
    precios = _serie(30, ruido=0.01) + [0]
    precios[-1] = round(precios[-2] * 1.20, 1)          # +20 % en un producto que suele moverse ±1 %
    s = senal_volatilidad(precios)
    assert s.inusual and s.z > 3.5 and s.cambio_ultimo == pytest.approx(20, abs=0.1) and s.cambio_tipico < 1.5


def test_variacion_normal_no_es_inusual():
    s = senal_volatilidad(_serie(30, ruido=0.05))
    assert not s.inusual and s.cambio_tipico is not None


def test_cambio_pequeno_en_producto_muy_estable_no_alarma():
    precios = [1000.0] * 20 + [1030.0]                    # +3 %: atípico, pero menor que el mínimo del 5 %
    assert senal_volatilidad(precios).inusual is False


def test_historia_corta_no_juzga():
    s = senal_volatilidad([100, 110, 130])
    assert s.inusual is False and s.z is None and s.cambio_ultimo is not None
    assert senal_volatilidad([100]).cambio_ultimo is None


def test_veredicto_y_conteo():
    assert veredicto(4.0, 5.0) == "gana" and veredicto(5.05, 5.0) == "empata" and veredicto(6.0, 5.0) == "pierde"
    assert veredicto(None, 5.0) == "sin_prueba"
    filas = [{"error_modelo": 4.0, "error_ingenuo": 5.0}, {"error_modelo": 5.0, "error_ingenuo": 5.0}, {"error_modelo": 7.0, "error_ingenuo": 5.0}]
    assert comparar_con_ingenuo(filas) == {"gana": 1, "empata": 1, "pierde": 1}


def test_serie_semanal_regular_con_huecos():
    fechas = _fechas(30)
    precios = _serie(30)
    del fechas[10:12], precios[10:12]                       # 2 semanas sin publicar: se interpolan
    s = preparar_serie(fechas, precios)
    assert len(s) == 30 and s.index.freqstr.startswith("W-FRI") and not s.isna().any()
    del fechas[3:8], precios[3:8]                           # hueco largo: queda el tramo continuo más reciente
    assert len(preparar_serie(fechas, precios)) < 25


# ---------------------------------------------------------------- pronóstico (statsmodels)
def test_pronostico_con_rango_y_backtesting():
    pytest.importorskip("statsmodels")
    from plazadata.modelos import pronosticar
    p = pronosticar(_fechas(40), _serie(40))
    assert p is not None and p.modelo.startswith("ETS")
    assert len(p.precio) == HORIZONTE and all(i < m < s for i, m, s in zip(p.inferior, p.precio, p.superior))
    assert p.pruebas == 8 and p.error_modelo is not None and 0 <= p.cobertura <= 100
    assert p.fechas[0] == date(2026, 11, 13)
    assert pronosticar(_fechas(8), _serie(8)) is None       # historia insuficiente


def test_entrenar_guarda_y_lee(tmp_path):
    pytest.importorskip("statsmodels")
    motor = crear_motor(f"sqlite:///{tmp_path / 'm.db'}")
    inicializar_esquema(motor)
    precios = _serie(30, ruido=0.01)
    precios[-1] = round(precios[-2] * 1.25, 1)
    with motor.begin() as con:
        con.execute(text("INSERT INTO mercado (id, nombre) VALUES (1, 'Medellín, Central Mayorista de Antioquia')"))
        con.execute(text("INSERT INTO producto (id, nombre) VALUES (1, 'Arroz de primera'), (2, 'Papa capira')"))
        filas = [{"f": f, "p": pid, "v": v} for pid, serie in ((1, precios), (2, _serie(30, semilla=5)))
                 for f, v in zip(_fechas(30), serie)]
        con.execute(text("INSERT INTO precio_semanal (fecha, producto_id, mercado_id, precio_promedio, precio_minimo, precio_maximo, fuente, cargado_en) "
                         "VALUES (:f, :p, 1, :v, :v, :v, 'prueba', '2026-11-07')"), filas)
    r = entrenar(motor, lambda: datetime(2026, 11, 8, 12, 0))
    assert r["series"] == 2 and r["con_pronostico"] == 2 and r["inusuales"] == 1
    assert r["gana"] + r["empata"] + r["pierde"] == 2 and 0 <= r["cobertura"] <= 100
    repo = ModelosRepository(motor)
    assert repo.senales(["Arroz de primera", "Papa capira"], "mayorista")["Arroz de primera"]["inusual"] is True
    d = repo.pronostico("Papa capira", "mayorista")
    assert d and len(d["puntos"]) == HORIZONTE and d["veredicto"] in ("gana", "empata", "pierde")
    assert repo.pronostico("Papa capira", "minorista") is None
    entrenar(motor, lambda: datetime(2026, 11, 9))         # repetir reemplaza, no duplica
    with motor.connect() as con:
        assert con.execute(text("SELECT COUNT(*) FROM pronostico_precio")).scalar() == 2 * HORIZONTE


# ---------------------------------------------------------------- API y /admin (resultados escritos a mano, sin entrenar)
@pytest.fixture
def modelo_escrito(app, cliente):
    precios = cliente.get("/api/precios/ultimo?producto=Papa capira&mercado=mayorista").json()[0]
    fecha = precios["fecha"]
    with app.state.engine.begin() as con:
        con.execute(text("INSERT INTO modelo_precio (producto, mercado, fecha_dato, modelo, error_modelo, error_ingenuo, cobertura, pruebas, "
                         "cambio_ultimo, cambio_tipico, z, inusual, generado_en) VALUES ('Papa capira', 'mayorista', :f, 'ETS (nivel)', "
                         "5.1, 6.0, 87.5, 8, 12.0, 2.0, 6.1, 1, :g)"), {"f": fecha, "g": datetime(2026, 11, 8, 12)})
        con.execute(text("INSERT INTO pronostico_precio (producto, mercado, horizonte, fecha, precio, inferior, superior) "
                         "VALUES ('Papa capira', 'mayorista', 1, :f, 3500, 3200, 3800)"), {"f": date.fromisoformat(fecha) + timedelta(weeks=1)})
    yield fecha
    with app.state.engine.begin() as con:
        con.execute(text("DELETE FROM pronostico_precio"))
        con.execute(text("DELETE FROM modelo_precio"))


def test_api_pronostico_e_inusual(cliente, modelo_escrito):
    r = cliente.get("/api/precios/pronostico?producto=Papa capira&mercado=mayorista")
    assert r.status_code == 200
    j = r.json()
    assert j["veredicto"] == "gana" and j["nivel_confianza"] == 80 and j["puntos"][0]["inferior"] == 3200 and j["fecha_dato"] == modelo_escrito
    assert cliente.get("/api/precios/pronostico?producto=Papa capira&mercado=minorista").status_code == 404
    p = cliente.get("/api/precios/ultimo?producto=Papa capira&mercado=mayorista").json()[0]
    assert p["inusual"] is True and p["variacion_tipica"] == 2.0
    assert "inusual" not in cliente.get("/api/precios/ultimo?producto=Papa capira&mercado=minorista").json()[0]


def test_admin_modelos(cliente, admin, modelo_escrito):
    m = cliente.get("/api/admin/informe", headers=admin).json()["modelos"]
    assert m["entrenado"] is True and m["series"] == 1 and m["gana"] == 1 and len(m["inusuales"]) == 1
    assert m["precision"][0]["pronostico"] == 3500 and m["generado_en"].startswith("2026-11-08 07:00")


def test_admin_sin_modelos(cliente, admin):
    assert cliente.get("/api/admin/informe", headers=admin).json()["modelos"]["entrenado"] is False

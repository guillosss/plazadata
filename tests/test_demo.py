"""Datos de demostración: se cargan, se ven en la comunidad, no inflan los informes y se borran por completo."""
import uuid

import pytest
from sqlalchemy import text

import cargar_demo
from plazadata.comunidad import ComunidadRepository
from plazadata.db import crear_motor, inicializar_esquema
from plazadata.repositories import CuentasRepository

CSRF = {"X-PlazaData": "1"}


@pytest.fixture
def motor(tmp_path):
    e = crear_motor(f"sqlite:///{tmp_path / 'demo.db'}")
    inicializar_esquema(e)
    return e


def test_cargar_y_borrar(motor):
    r = cargar_demo.cargar(motor, "clave-demo-123")
    nr, np_ = len(cargar_demo.RESTAURANTES), len(cargar_demo.PROVEEDORES)
    assert r == {"restaurantes": nr, "proveedores": np_, "opiniones": len(cargar_demo.OPINIONES) + 1}
    com = ComunidadRepository(motor)
    lista = com.listar("", None, "mejor", 50)
    assert len(lista) == np_ and all(p["ejemplo"] for p in lista)            # la app muestra la franja «Datos de ejemplo»
    with motor.connect() as con:
        assert con.execute(text("SELECT COUNT(*) FROM resena WHERE oculta = 1")).scalar() == 1   # la de la moderación
        assert not any("Demo" in n for (n,) in con.execute(text("SELECT nombre FROM proveedor")))
    # No inflan los informes
    m = com.metricas()
    assert m["proveedores"] == 0 and m["resenas"] == 0 and m["ocultas"] == 0 and m["con_reportes"] == 0
    assert CuentasRepository(motor).contar_usuarios() == 0
    # Cargar dos veces no duplica
    cargar_demo.cargar(motor, "otra-clave-456")
    assert len(com.listar("", None, "mejor", 50)) == np_
    assert cargar_demo.borrar(motor) == (nr, np_)
    with motor.connect() as con:
        for t in ("usuario", "proveedor", "resena", "reporte_resena", "canasta_item", "alerta"):
            assert con.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() == 0, t


def test_datos_reales_si_cuentan(motor):
    cargar_demo.cargar(motor, "clave-demo-123")
    repo = CuentasRepository(motor)
    real = repo.crear_usuario(f"real-{uuid.uuid4().hex[:6]}@ejemplo.com", "Restaurante real", "x", cargar_demo.ahora_utc())
    com = ComunidadRepository(motor)
    pid = com.crear("Proveedor real", "proveedor real", "carnes", None, real, cargar_demo.ahora_utc())
    com.guardar_resena(pid, real, 4, "Bien", cargar_demo.ahora_utc())
    assert com.proveedor(pid)["ejemplo"] == 0                               # lo real no lleva la franja
    m = com.metricas()
    assert m["proveedores"] == 1 and m["resenas"] == 1 and repo.contar_usuarios() == 1


def test_no_se_puede_registrar_el_dominio_demo(cliente):
    r = cliente.post("/api/cuenta/registro", json={"correo": "x@demo.plazadata.test", "clave": "clave-segura-123", "acepta_datos": True},
                     headers=CSRF)
    assert r.status_code == 422

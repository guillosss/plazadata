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
    assert {k: r[k] for k in ("restaurantes", "proveedores", "opiniones")} == {
        "restaurantes": nr, "proveedores": np_, "opiniones": len(cargar_demo.OPINIONES) + 1}
    assert r["eventos"] > 300 and r["navegadores"] == cargar_demo.NAVEGADORES_SIMULADOS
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
        for t in ("usuario", "proveedor", "resena", "reporte_resena", "canasta_item", "alerta", "evento_uso"):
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


# ---------------------------------------------------------------- uso simulado e inteligencia de mercado
from plazadata.informes import InformesRepository, InformesService, puntaje_bayesiano, sello_proveedor  # noqa: E402


def _informes(motor) -> InformesService:
    return InformesService(InformesRepository(motor), ComunidadRepository(motor), historial=lambda: [],
                           actualizando=lambda: False, reloj=cargar_demo.ahora_utc)


def test_uso_simulado_solo_si_se_pide(motor):
    cargar_demo.cargar(motor, "clave-demo-123")
    svc = _informes(motor)
    real = svc.generar()
    assert real.con_ejemplo is False and real.kpis[0].valor == 0          # sin datos reales: todo en cero
    assert real.mercado.proveedores == [] and real.mercado.demanda == []
    ej = svc.generar(con_ejemplo=True)
    assert ej.con_ejemplo is True and ej.kpis[0].valor == cargar_demo.NAVEGADORES_SIMULADOS
    m = ej.mercado
    assert len(m.proveedores) == len(cargar_demo.PROVEEDORES) and all(p.ejemplo for p in m.proveedores)
    assert [p.posicion for p in m.proveedores] == list(range(1, len(m.proveedores) + 1))
    puntajes = [p.puntaje for p in m.proveedores if p.puntaje is not None]
    assert puntajes == sorted(puntajes, reverse=True)
    assert m.demanda and m.demanda[0].interes >= m.demanda[-1].interes and any(f.alertas for f in m.demanda)
    assert m.categorias and m.zonas and m.hallazgos
    assert sum(c.proveedores for c in m.categorias) == len(cargar_demo.PROVEEDORES)


def test_uso_real_y_simulado_separados(motor):
    cargar_demo.cargar(motor, "clave-demo-123")
    with motor.begin() as con:
        con.execute(text("INSERT INTO evento_uso (cliente, evento, detalle, creado_en) VALUES ('navegador-real-1', 'abrir_app', NULL, :t)"),
                    {"t": cargar_demo.ahora_utc()})
    svc = _informes(motor)
    assert svc.generar().kpis[0].valor == 1
    assert svc.generar(con_ejemplo=True).kpis[0].valor == cargar_demo.NAVEGADORES_SIMULADOS + 1
    cargar_demo.borrar(motor)
    with motor.connect() as con:                                            # borrar no toca el uso real
        assert con.execute(text("SELECT COUNT(*) FROM evento_uso")).scalar() == 1


def test_sello_y_puntaje():
    assert sello_proveedor(None, 0) == "Pocas opiniones" and sello_proveedor(5.0, 2) == "Pocas opiniones"
    assert sello_proveedor(4.6, 6) == "Destacado" and sello_proveedor(4.6, 4) == "Recomendado"
    assert sello_proveedor(2.5, 5) == "En observación" and sello_proveedor(3.4, 5) == "Regular"
    assert puntaje_bayesiano(5.0, 1) < puntaje_bayesiano(4.6, 20)           # una sola opinión de 5★ no gana


def test_identificador_ejemplo_reservado(cliente):
    r = cliente.post("/api/evento", json={"cliente": "ejemplo-001-abcdef", "evento": "abrir_app"})
    assert r.status_code == 422


def test_informe_admin_con_ejemplo(cliente, admin):
    a = cliente.get("/api/admin/informe", headers=admin)
    b = cliente.get("/api/admin/informe?ejemplo=true", headers=admin)
    assert a.status_code == b.status_code == 200
    assert a.json()["con_ejemplo"] is False and b.json()["con_ejemplo"] is True
    assert set(a.json()["mercado"]) == {"hallazgos", "proveedores", "demanda", "categorias", "zonas", "criterios_top"}
    assert cliente.get("/api/admin/resumen?ejemplo=true", headers=admin).status_code == 200

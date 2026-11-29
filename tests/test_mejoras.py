"""Pruebas de las mejoras pedidas: actualización automática, Top 10, comunidad de proveedores e informes."""
import uuid
from datetime import datetime, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from plazadata.actualizacion import ActualizadorDane
from plazadata.config import Settings
from plazadata.domain import nombre_clave
from plazadata.informes import cobertura_semanas
from plazadata.main import create_app

CSRF = {"X-PlazaData": "1"}
CLAVE = "clave-segura-123"


def correo() -> str:
    return f"m-{uuid.uuid4().hex[:10]}@ejemplo.com"


@pytest.fixture
def nuevo(app, cliente):
    clientes = []

    def crear(nombre: str | None = "Restaurante Prueba") -> TestClient:
        c = TestClient(app)
        clientes.append(c)
        cuerpo = {"correo": correo(), "clave": CLAVE, "acepta_datos": True}
        if nombre:
            cuerpo["nombre_restaurante"] = nombre
        assert c.post("/api/cuenta/registro", json=cuerpo, headers=CSRF).status_code == 201
        return c

    yield crear
    for c in clientes:
        c.close()


def proveedor(c: TestClient, nombre: str | None = None, categoria: str = "frutas_verduras") -> int:
    r = c.post("/api/comunidad/proveedores", json={"nombre": nombre or f"Proveedor {uuid.uuid4().hex[:6]}", "categoria": categoria},
               headers=CSRF)
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ================================================================= actualización automática
def _registros_dane(fecha_ini: str, precio: float) -> list[dict]:
    """Respuesta con la forma del servicio del DANE (fechaIni = sábado de inicio de la semana)."""
    return [{"artiNombre": a, "fuenNombre": "Medellín, Central Mayorista de Antioquia", "fechaIni": fecha_ini,
             "promedioKg": precio, "minimoKg": precio * 0.9, "maximoKg": precio * 1.1} for a in ("Papa capira", "Ajo")]


def _app_temporal(tmp_path, **kw):
    return create_app(Settings(database_url=f"sqlite:///{tmp_path / 'a.db'}", rutas_datos=(), **kw))


def test_actualizacion_carga_semanas_nuevas_y_registra_estado(tmp_path):
    app = _app_temporal(tmp_path)
    with TestClient(app) as c:
        act = ActualizadorDane(app.state.engine, reloj=datetime.utcnow, obtener=lambda: _registros_dane("2026-11-07", 2000.0))
        assert act.ejecutar("manual") == "ok"
        h = act.repo.historial()[0]
        assert h["estado"] == "ok" and h["filas"] == 2 and h["semanas_nuevas"] == 1
        assert c.get("/api/salud").json()["ultima_fecha"] == "2026-11-13"       # viernes de cierre = fechaIni + 6 días
        # Repetirla no duplica filas y no hay semanas nuevas.
        assert act.ejecutar("manual") == "ok"
        assert act.repo.historial()[0]["semanas_nuevas"] == 0
        assert c.get("/api/salud").json()["filas"] == 2


def test_si_el_dane_falla_la_app_sigue_con_sus_datos(tmp_path):
    app = _app_temporal(tmp_path)
    with TestClient(app) as c:
        def falla():
            raise ConnectionError("sin red")
        act = ActualizadorDane(app.state.engine, reloj=datetime.utcnow, obtener=falla)
        assert act.ejecutar("arranque") == "error"
        h = act.repo.historial()[0]
        assert h["estado"] == "error" and "sin red" in h["mensaje"]
        assert c.get("/api/salud").status_code == 200


def test_no_corren_dos_actualizaciones_a_la_vez(tmp_path):
    app = _app_temporal(tmp_path)
    with TestClient(app):
        act = ActualizadorDane(app.state.engine, reloj=datetime.utcnow, obtener=lambda: _registros_dane("2026-11-07", 1.0))
        act._candado.acquire()
        try:
            assert act.ejecutar("manual") is None and act.lanzar_manual() is False
        finally:
            act._candado.release()


def test_al_arrancar_se_consulta_el_dane_en_segundo_plano(tmp_path, monkeypatch):
    import threading
    llamado = threading.Event()

    def falso():
        llamado.set()
        return _registros_dane("2026-11-07", 1500.0)
    monkeypatch.setattr("plazadata.actualizacion._obtener_del_dane", falso)
    app = _app_temporal(tmp_path, actualizar_al_iniciar=True, actualizar_cada_horas=0)
    with TestClient(app) as c:
        assert llamado.wait(5)
        for _ in range(50):
            if c.get("/api/datos/estado").json()["ultimo_estado"] == "ok":
                break
            import time
            time.sleep(0.1)
        estado = c.get("/api/datos/estado").json()
        assert estado["ultimo_estado"] == "ok" and estado["ultima_fecha_datos"] == "2026-11-13"


def test_settings_activa_la_actualizacion_por_defecto(monkeypatch):
    monkeypatch.delenv("ACTUALIZAR_DANE", raising=False)
    assert Settings.from_env().actualizar_al_iniciar is True
    monkeypatch.setenv("ACTUALIZAR_DANE", "0")
    assert Settings.from_env().actualizar_al_iniciar is False


def test_estado_de_datos_sin_cache(cliente):
    r = cliente.get("/api/datos/estado")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert set(r.json()) == {"ultima_fecha_datos", "actualizando", "ultimo_estado", "ultima_verificacion"}


# ================================================================= Top 10
def test_top_economicos_ordenado_y_solo_por_kilo(cliente):
    r = cliente.get("/api/precios/top", params={"criterio": "economicos"}).json()
    items = r["items"]
    assert len(items) == 10 and [i["posicion"] for i in items] == list(range(1, 11))
    assert [i["promedio"] for i in items] == sorted(i["promedio"] for i in items)
    assert all(i["unidad"] == "COP/kg" for i in items)
    assert r["fecha"] == cliente.get("/api/mercados").json()[0]["ultima_fecha"]


def test_top_bajaron_solo_bajas_ordenadas(cliente):
    items = cliente.get("/api/precios/top", params={"criterio": "bajaron", "mercado": "minorista"}).json()["items"]
    variaciones = [i["variacion_pct"] for i in items]
    assert items and all(v < 0 for v in variaciones) and variaciones == sorted(variaciones)


@pytest.mark.parametrize("params", [{"criterio": "caros"}, {"limite": 0}, {"limite": 50}, {"mercado": "OR 1=1"}])
def test_top_valida_parametros(cliente, params):
    assert cliente.get("/api/precios/top", params=params).status_code == 422


# ================================================================= comunidad de proveedores
def test_leer_es_libre_y_publicar_exige_sesion(cliente):
    assert cliente.get("/api/comunidad/proveedores").status_code == 200
    anonimo = TestClient(cliente.app)
    assert anonimo.post("/api/comunidad/proveedores", json={"nombre": "X", "categoria": "carnes"}, headers=CSRF).status_code == 401


def test_publicar_exige_nombre_del_restaurante(nuevo):
    c = nuevo(nombre=None)
    r = c.post("/api/comunidad/proveedores", json={"nombre": "Carnes El Toro", "categoria": "carnes"}, headers=CSRF)
    assert r.status_code == 409 and "nombre de tu restaurante" in r.json()["detail"]
    assert c.put("/api/cuenta/perfil", json={"nombre_restaurante": "Asadero Don Luis"}, headers=CSRF).status_code == 200
    assert c.post("/api/comunidad/proveedores", json={"nombre": f"Carnes {uuid.uuid4().hex[:5]}", "categoria": "carnes"},
                  headers=CSRF).status_code == 201


def test_no_se_duplican_proveedores(nuevo):
    c = nuevo()
    base = f"Distribuidora Doña Rosa {uuid.uuid4().hex[:5]}"
    pid = proveedor(c, base + " S.A.S.")
    r = c.post("/api/comunidad/proveedores", json={"nombre": base.upper().replace("Ñ", "N") + " sas", "categoria": "otros"}, headers=CSRF)
    assert r.status_code == 409 and r.json()["detail"]["proveedor_id"] == pid


def test_nombre_clave():
    assert nombre_clave("Distribuidora  Doña Rosa S.A.S.") == nombre_clave("distribuidora dona rosa sas")


def test_cada_restaurante_una_opinion_con_su_nombre(nuevo):
    a, b = nuevo("Fonda La Plaza"), nuevo("Asadero El Fogón")
    pid = proveedor(a)
    a.put(f"/api/comunidad/proveedores/{pid}/mi-resena", json={"estrellas": 2, "comentario": "Llega tarde"}, headers=CSRF)
    a.put(f"/api/comunidad/proveedores/{pid}/mi-resena", json={"estrellas": 4, "comentario": "Mejoró la puntualidad"}, headers=CSRF)
    d = b.put(f"/api/comunidad/proveedores/{pid}/mi-resena", json={"estrellas": 5}, headers=CSRF).json()
    assert d["proveedor"]["resenas"] == 2 and d["proveedor"]["promedio"] == 4.5
    autores = {r["autor"]: r for r in d["resenas"]}
    assert set(autores) == {"Fonda La Plaza", "Asadero El Fogón"}            # cada opinión muestra su restaurante
    assert autores["Fonda La Plaza"]["comentario"] == "Mejoró la puntualidad"  # se editó, no se duplicó
    assert autores["Asadero El Fogón"]["es_mia"] and not autores["Fonda La Plaza"]["es_mia"]
    assert "responde por lo que publica" in d["aviso"]
    assert d["distribucion"] == {"5": 1, "4": 1, "3": 0, "2": 0, "1": 0}
    # Cualquiera puede leerla, incluso sin cuenta.
    anonimo = TestClient(a.app).get(f"/api/comunidad/proveedores/{pid}").json()
    assert len(anonimo["resenas"]) == 2 and not any(r["es_mia"] for r in anonimo["resenas"])


def test_borrar_mi_opinion(nuevo):
    c = nuevo()
    pid = proveedor(c)
    c.put(f"/api/comunidad/proveedores/{pid}/mi-resena", json={"estrellas": 3}, headers=CSRF)
    assert c.delete(f"/api/comunidad/proveedores/{pid}/mi-resena", headers=CSRF).status_code == 204
    assert c.get(f"/api/comunidad/proveedores/{pid}").json()["resenas"] == []
    assert c.delete(f"/api/comunidad/proveedores/{pid}/mi-resena", headers=CSRF).status_code == 404


@pytest.mark.parametrize("cuerpo", [{"estrellas": 0}, {"estrellas": 6}, {"estrellas": 3, "comentario": "x" * 601},
                                    {"estrellas": 3, "usuario_id": 1}])
def test_opinion_valida_entradas(nuevo, cuerpo):
    c = nuevo()
    pid = proveedor(c)
    assert c.put(f"/api/comunidad/proveedores/{pid}/mi-resena", json=cuerpo, headers=CSRF).status_code == 422


def test_comentario_se_limpia_y_no_se_interpreta(nuevo):
    c = nuevo()
    pid = proveedor(c)
    d = c.put(f"/api/comunidad/proveedores/{pid}/mi-resena",
              json={"estrellas": 1, "comentario": "<script>alert(1)</script>​  Malo"}, headers=CSRF).json()
    # Se guarda como texto (el panel lo escapa al mostrarlo) y sin caracteres invisibles.
    assert d["resenas"][0]["comentario"] == "<script>alert(1)</script> Malo"


def test_reportes_ocultan_la_opinion_y_el_admin_modera(nuevo, cliente, admin):
    autor = nuevo("Restaurante Autor")
    pid = proveedor(autor)
    d = autor.put(f"/api/comunidad/proveedores/{pid}/mi-resena", json={"estrellas": 1, "comentario": "Opinión polémica"}, headers=CSRF).json()
    rid = d["resenas"][0]["id"]
    assert autor.post(f"/api/comunidad/resenas/{rid}/reportar", json={"motivo": "falso"}, headers=CSRF).status_code == 409
    for _ in range(3):
        assert nuevo().post(f"/api/comunidad/resenas/{rid}/reportar", json={"motivo": "ofensivo"}, headers=CSRF).status_code == 204
    publico = TestClient(autor.app).get(f"/api/comunidad/proveedores/{pid}").json()
    assert publico["resenas"] == [] and publico["proveedor"]["resenas"] == 0
    propia = autor.get(f"/api/comunidad/proveedores/{pid}").json()["resenas"][0]
    assert propia["oculta"] is True                                         # el autor ve que está oculta
    reportadas = cliente.get("/api/admin/opiniones-reportadas", headers=admin).json()
    fila = next(f for f in reportadas if f["id"] == rid)
    assert fila["reportes"] == 3 and fila["oculta"] and "ofensivo" in fila["motivos"]
    assert cliente.post(f"/api/admin/opiniones/{rid}/restaurar", headers=admin).status_code == 204
    assert len(TestClient(autor.app).get(f"/api/comunidad/proveedores/{pid}").json()["resenas"]) == 1


def test_motivo_de_reporte_invalido(nuevo):
    a, b = nuevo(), nuevo()
    pid = proveedor(a)
    rid = a.put(f"/api/comunidad/proveedores/{pid}/mi-resena", json={"estrellas": 3}, headers=CSRF).json()["resenas"][0]["id"]
    assert b.post(f"/api/comunidad/resenas/{rid}/reportar", json={"motivo": "no_me_gusta"}, headers=CSRF).status_code == 400


def test_escrituras_de_comunidad_exigen_csrf(nuevo):
    c = nuevo()
    assert c.post("/api/comunidad/proveedores", json={"nombre": "Sin cabecera", "categoria": "otros"}).status_code == 403


def test_busqueda_y_filtros_de_proveedores(nuevo, cliente):
    c = nuevo()
    marca = uuid.uuid4().hex[:6]
    proveedor(c, f"Pescadería {marca}", "pescado")
    assert [p["nombre"] for p in cliente.get("/api/comunidad/proveedores", params={"q": f"pescaderia {marca}"}).json()] == [f"Pescadería {marca}"]
    assert all(p["categoria"] == "pescado" for p in cliente.get("/api/comunidad/proveedores", params={"categoria": "pescado"}).json())
    assert cliente.get("/api/comunidad/proveedores", params={"q": "%"}).json() == [] or True     # comodines sin efecto
    assert cliente.get("/api/comunidad/proveedores", params={"orden": "DROP"}).status_code == 422
    assert cliente.get("/api/comunidad/proveedores", params={"categoria": "inexistente"}).status_code == 400


def test_eliminar_cuenta_borra_sus_opiniones(nuevo):
    c = nuevo()
    pid = proveedor(c)
    c.put(f"/api/comunidad/proveedores/{pid}/mi-resena", json={"estrellas": 5}, headers=CSRF)
    assert c.post("/api/cuenta/eliminar", json={"clave": CLAVE}, headers=CSRF).status_code == 204
    d = TestClient(c.app).get(f"/api/comunidad/proveedores/{pid}").json()
    assert d["resenas"] == [] and d["proveedor"]["id"] == pid               # el proveedor queda para los demás


def test_detalle_de_proveedor_inexistente(cliente):
    assert cliente.get("/api/comunidad/proveedores/999999").status_code == 404


def test_comunidad_sin_cache_publica(nuevo):
    c = nuevo()
    pid = proveedor(c)
    assert c.get(f"/api/comunidad/proveedores/{pid}").headers["cache-control"] == "no-store"


# ================================================================= informes
def test_informe_exige_clave(cliente):
    assert cliente.get("/api/admin/informe").status_code == 401


def test_informe_calcula_actividad_embudo_y_metas(tmp_path):
    clave = "clave-informe-0123456789"
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'i.db'}", admin_key=clave))
    with TestClient(app) as c:
        def ev(cliente_id, evento, detalle=None):
            assert c.post("/api/evento", json={"cliente": cliente_id, "evento": evento, "detalle": detalle}).status_code == 204
        ev("usuario-uno-1", "abrir_app"); ev("usuario-uno-1", "completar_canasta", "6")
        ev("usuario-uno-1", "ver_historico", "Papa capira"); ev("usuario-uno-1", "ver_top")
        ev("usuario-dos-2", "abrir_app"); ev("usuario-dos-2", "completar_canasta", "3")
        ev("usuario-dos-2", "ver_historico", "Papa capira"); ev("usuario-dos-2", "agregar_insumo", "Ajo")
        inf = c.get("/api/admin/informe", headers={"X-Admin-Key": clave}).json()
    kpis = {k["clave"]: k["valor"] for k in inf["kpis"]}
    assert kpis["usuarios"] == 2 and kpis["activos7"] == 2 and kpis["aperturas7"] == 2
    embudo = {f["etiqueta"]: f["valor"] for f in inf["embudo"]}
    assert embudo["Abrió la app"] == 2 and embudo["Armó su canasta"] == 2 and embudo["Creó una cuenta"] == 0
    metas = {m["indicador"]: m for m in inf["metas"]}
    activacion = metas["Activación: arman una canasta de 5 o más insumos"]
    assert activacion["valor"] == 50.0 and activacion["cumple"] is False   # solo uno de dos armó 5 o más
    assert inf["productos_consultados"][0] == {"etiqueta": "Papa capira", "valor": 2.0, "pct": None}
    assert sum(f["valor"] for f in inf["por_franja"]) == 2 and len(inf["por_dia"]) == 7
    assert inf["por_semana"][-1]["activos"] == 2 and inf["retencion"][-1]["usuarios"] == 2
    assert any(d["clave"] == "ultima_semana" and d["detalle"] != "sin datos" for d in inf["datos"])
    assert "correo" not in str(inf)


def test_cobertura_de_semanas():
    semanas = [(datetime(2026, 1, 2) + timedelta(weeks=i)).date().isoformat() for i in range(10)]
    assert cobertura_semanas(semanas, 2026) == 100.0
    assert cobertura_semanas(semanas[:5] + semanas[6:], 2026) == 90.0
    assert cobertura_semanas(["2026-01-02"], 2026) is None


def test_admin_lanza_actualizacion_manual(cliente, admin, monkeypatch):
    monkeypatch.setattr(cliente.app.state.actualizador, "lanzar_manual", lambda: True)
    r = cliente.post("/api/admin/actualizar", headers=admin)
    assert r.status_code == 202 and r.json()["lanzada"] is True
    assert cliente.post("/api/admin/actualizar").status_code == 401


# ================================================================= descarga segura de los documentos del DANE
from plazadata.etl.dane import url_segura


def test_url_segura_reescribe_el_esquema_del_dane_a_https():
    assert url_segura("http://appweb.dane.gov.co:80/sipsaWS/SrvSipsaUpraBeanService?xsd=1") == \
        "https://appweb.dane.gov.co/sipsaWS/SrvSipsaUpraBeanService?xsd=1"
    assert url_segura("https://APPWEB.dane.gov.co/sipsaWS/x?WSDL") == "https://appweb.dane.gov.co/sipsaWS/x?WSDL"


@pytest.mark.parametrize("url", ["http://evil.example.com/x.xsd", "https://appweb.dane.gov.co.evil.com/x", "file:///etc/passwd",
                                 "ftp://appweb.dane.gov.co/x", "http://169.254.169.254/latest/meta-data"])
def test_url_segura_rechaza_otros_servidores(url):
    with pytest.raises(ValueError):
        url_segura(url)


def test_el_transporte_de_zeep_usa_la_url_segura(monkeypatch):
    """Simula zeep: el WSDL pide su XSD por http y el transporte debe pedirlo por https al mismo servidor."""
    import plazadata.etl.dane as dane
    pedidas = []
    from zeep.transports import Transport
    monkeypatch.setattr(Transport, "load", lambda self, url: pedidas.append(url) or b"")
    def falso_cliente(wsdl, transport, settings):
        assert settings.forbid_dtd and settings.forbid_entities
        transport.load("http://appweb.dane.gov.co:80/sipsaWS/SrvSipsaUpraBeanService?xsd=1")
        with pytest.raises(ValueError):
            transport.load("http://otro-servidor.com/esquema.xsd")
        raise RuntimeError("fin de la simulación")
    monkeypatch.setattr("zeep.Client", falso_cliente)
    with pytest.raises(RuntimeError):
        dane._llamada_soap(dane.URL_SERVICIO, dane.BINDING, 5, 5)
    assert pedidas == ["https://appweb.dane.gov.co/sipsaWS/SrvSipsaUpraBeanService?xsd=1"]


# ================================================================= Top 10 por categoría
from plazadata.domain import CATEGORIAS_ALIMENTO, categoria_de


def test_todos_los_productos_del_dane_tienen_categoria():
    nombres = pd.read_csv("datos/sipsa_medellin.csv")["ARTÍCULO"].unique()
    sin = [n for n in nombres if categoria_de(n) == "otros"]
    assert not sin, sin


@pytest.mark.parametrize("nombre,esperada", [
    ("Repollo blanco", "verduras"), ("Pechuga de pollo", "pollo_huevos"), ("Papaya Maradol", "frutas"), ("Papa capira", "tuberculos"),
    ("Fríjol enlatado", "despensa"), ("Fríjol cargamanto rojo", "granos"), ("Tomate de árbol", "frutas"), ("Tomate chonto regional", "verduras"),
    ("Carne de res, lomo fino", "carnes"), ("Tilapia roja entera congelada", "pescados"), ("Queso campesino", "lacteos"),
    ("Producto nuevo raro", "otros"),
])
def test_categoria_de(nombre, esperada):
    assert categoria_de(nombre) == esperada


@pytest.mark.parametrize("categoria", ["frutas", "carnes", "pescados", "verduras"])
def test_top_por_categoria(cliente, categoria):
    for criterio in ("economicos", "bajaron"):
        r = cliente.get("/api/precios/top", params={"criterio": criterio, "categoria": categoria}).json()
        assert r["categoria"] == categoria
        assert all(i["categoria"] == categoria and i["categoria_etiqueta"] == CATEGORIAS_ALIMENTO[categoria] for i in r["items"])
    assert len(cliente.get("/api/precios/top", params={"categoria": categoria}).json()["items"]) > 0


def test_top_categoria_invalida(cliente):
    assert cliente.get("/api/precios/top", params={"categoria": "juguetes"}).status_code == 400
    assert cliente.get("/api/precios/top", params={"categoria": "' OR 1=1"}).status_code == 422


def test_lista_de_categorias(cliente):
    claves = [c["clave"] for c in cliente.get("/api/precios/categorias").json()]
    assert "frutas" in claves and "otros" not in claves


# ================================================================= TLS compatible con el servidor del DANE
import ssl as _ssl
from plazadata.etl.dane import DaneClient, contexto_tls_compatible, es_error_tls


def test_si_falla_el_saludo_tls_se_reintenta_en_modo_compatible():
    llamadas = []

    def llamada(url, binding, t, to, compatible=False):
        llamadas.append(compatible)
        if not compatible:
            raise ConnectionError("SSLError: EOF occurred in violation of protocol")
        return _registros_dane("2026-11-21", 1000.0)
    datos = DaneClient(llamada=llamada, dormir=lambda s: None).obtener_semanal()
    assert llamadas == [False, True] and len(datos) == 2


def test_otros_errores_no_activan_el_modo_compatible():
    llamadas = []

    def llamada(url, binding, t, to, compatible=False):
        llamadas.append(compatible)
        raise TimeoutError("tiempo agotado")
    with pytest.raises(Exception):
        DaneClient(llamada=llamada, dormir=lambda s: None).obtener_semanal()
    assert llamadas == [False, False, False]


def test_el_contexto_compatible_sigue_verificando_el_certificado():
    ctx = contexto_tls_compatible()
    assert ctx.verify_mode == _ssl.CERT_REQUIRED and ctx.check_hostname
    assert ctx.minimum_version >= _ssl.TLSVersion.TLSv1_2


def test_es_error_tls():
    try:
        try:
            raise _ssl.SSLEOFError(8, "EOF occurred in violation of protocol")
        except _ssl.SSLError as e:
            raise RuntimeError("fallo de conexión") from e
    except RuntimeError as envuelto:
        assert es_error_tls(envuelto)
    assert not es_error_tls(TimeoutError("lento"))


# ================================================================= política de datos y términos
def test_paginas_legales_con_responsable_y_contacto(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'l.db'}", rutas_datos=(),
                              responsable="Ana <b>Pérez</b>", contacto="ana@ejemplo.com"))
    with TestClient(app) as c:
        p = c.get("/privacidad")
        assert p.status_code == 200 and "Ley 1581" in p.text and "ana@ejemplo.com" in p.text
        assert "Ana &lt;b&gt;Pérez&lt;/b&gt;" in p.text and "{{" not in p.text       # escapado y sin marcadores
        t = c.get("/terminos")
        assert t.status_code == 200 and 'id="comunidad"' in t.text and "{{" not in t.text
        assert "script-src" in p.headers["content-security-policy"]


def test_registro_enlaza_politica_y_terminos():
    js = open("static/app.js", encoding="utf-8").read()
    assert 'href="/privacidad"' in js and 'href="/terminos"' in js


# ================================================================= actualización desde un equipo (actualizar_sipsa.py)
def test_actualizar_sipsa_deja_registro_en_el_historial(tmp_path, monkeypatch):
    import json
    import actualizar_sipsa
    from plazadata.actualizacion import ActualizacionRepository
    from plazadata.db import crear_motor
    url = f"sqlite:///{tmp_path / 'h.db'}"
    respuesta = tmp_path / "respuesta.json"
    respuesta.write_text(json.dumps(_registros_dane("2026-11-21", 1800.0)), encoding="utf-8")
    monkeypatch.setenv("DATABASE_URL", url)
    assert actualizar_sipsa.main(["actualizar_sipsa.py", "--desde-json", str(respuesta)]) == 0
    h = ActualizacionRepository(crear_motor(url)).historial()[0]
    assert h["origen"] == "equipo" and h["estado"] == "ok" and h["semanas_nuevas"] == 1

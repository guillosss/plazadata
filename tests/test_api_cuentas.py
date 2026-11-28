"""Pruebas de cuentas: registro, ingreso, sesiones, aislamiento entre usuarios (multiusuario) y seguridad."""
import uuid

import pytest
from fastapi.testclient import TestClient

from plazadata.cuentas import huella_token
from plazadata.db import sesion
from sqlalchemy import select

CSRF = {"X-PlazaData": "1"}
CLAVE = "clave-segura-123"


def correo_unico() -> str:
    return f"prueba-{uuid.uuid4().hex[:10]}@ejemplo.com"


@pytest.fixture
def nuevo(app, cliente):
    """Un navegador nuevo (cookies propias) sobre la misma aplicación ya iniciada por ``cliente``."""
    clientes = []

    def crear() -> TestClient:
        c = TestClient(app)
        clientes.append(c)
        return c

    yield crear
    for c in clientes:
        c.close()


def registrar(c: TestClient, direccion: str, **extra):
    cuerpo = {"correo": direccion, "clave": CLAVE, "nombre_restaurante": "Restaurante de prueba", "acepta_datos": True, **extra}
    return c.post("/api/cuenta/registro", json=cuerpo, headers=CSRF)


# ------------------------------------------------------------ registro e ingreso
def test_registro_crea_sesion_y_perfil(nuevo):
    c, correo = nuevo(), correo_unico()
    r = registrar(c, correo.upper())                         # el correo se normaliza a minúsculas
    assert r.status_code == 201 and r.json()["correo"] == correo
    galleta = r.headers["set-cookie"].lower()
    assert "pd_sesion=" in galleta and "httponly" in galleta and "samesite=lax" in galleta
    assert "hash_clave" not in r.text and CLAVE not in r.text
    assert c.get("/api/cuenta/yo").json()["nombre_restaurante"] == "Restaurante de prueba"


def test_correo_repetido_da_409(nuevo):
    correo = correo_unico()
    assert registrar(nuevo(), correo).status_code == 201
    assert registrar(nuevo(), correo).status_code == 409


@pytest.mark.parametrize("cambio", [
    {"clave": "corta"},                         # menos de 10 caracteres
    {"clave": " clave-con-espacios "},
    {"correo": "no-es-un-correo"},
    {"acepta_datos": False},                    # sin autorización de tratamiento de datos (Ley 1581)
    {"es_admin": True},                         # campos desconocidos rechazados
])
def test_registro_valida_entradas(nuevo, cambio):
    assert registrar(nuevo(), correo_unico(), **cambio).status_code == 422


def test_ingreso_correcto_e_incorrecto(nuevo):
    correo = correo_unico()
    registrar(nuevo(), correo)
    c = nuevo()
    malo = c.post("/api/cuenta/ingresar", json={"correo": correo, "clave": "otra-clave-999"}, headers=CSRF)
    inexistente = c.post("/api/cuenta/ingresar", json={"correo": correo_unico(), "clave": CLAVE}, headers=CSRF)
    assert malo.status_code == inexistente.status_code == 401
    assert malo.json() == inexistente.json()                 # no revela qué correos tienen cuenta
    assert c.get("/api/cuenta/yo").status_code == 401
    assert c.post("/api/cuenta/ingresar", json={"correo": correo, "clave": CLAVE}, headers=CSRF).status_code == 200
    assert c.get("/api/cuenta/yo").json()["correo"] == correo


def test_salir_invalida_la_sesion_en_el_servidor(nuevo):
    c = nuevo()
    registrar(c, correo_unico())
    token = c.cookies.get("pd_sesion")
    assert c.post("/api/cuenta/salir", headers=CSRF).status_code == 204
    otro = nuevo()
    otro.cookies.set("pd_sesion", token)                     # reusar el token viejo ya no sirve
    assert otro.get("/api/cuenta/yo").status_code == 401


def test_la_base_guarda_la_huella_y_no_el_token(nuevo, app):
    c = nuevo()
    registrar(c, correo_unico())
    token = c.cookies.get("pd_sesion")
    with app.state.engine.connect() as con:
        huellas = {f[0] for f in con.execute(select(sesion.c.huella_token))}
    assert token not in huellas and huella_token(token) in huellas


def test_token_inventado_no_entra(nuevo):
    c = nuevo()
    c.cookies.set("pd_sesion", "token-inventado")
    assert c.get("/api/cuenta/yo").status_code == 401
    assert c.get("/api/cuenta/preferencias").status_code == 401


# ------------------------------------------------------------ preferencias y multiusuario
PREFS_A = {"mercado": "minorista", "canasta": ["Papa capira", "Ajo"],
           "alertas": {"Papa capira": {"umbral": 7.5, "activa": True}}}
PREFS_B = {"mercado": "mayorista", "canasta": ["Aguacate Hass"], "alertas": {}}


def test_preferencias_vacias_al_crear_la_cuenta(nuevo):
    c = nuevo()
    registrar(c, correo_unico())
    assert c.get("/api/cuenta/preferencias").json() == {"mercado": "mayorista", "canasta": [], "alertas": {}}


def test_cada_usuario_ve_solo_sus_preferencias(nuevo):
    a, b = nuevo(), nuevo()
    correo_a = correo_unico()
    registrar(a, correo_a)
    registrar(b, correo_unico())
    assert a.put("/api/cuenta/preferencias", json=PREFS_A, headers=CSRF).status_code == 200
    assert b.put("/api/cuenta/preferencias", json=PREFS_B, headers=CSRF).status_code == 200
    assert a.get("/api/cuenta/preferencias").json() == PREFS_A
    assert b.get("/api/cuenta/preferencias").json() == PREFS_B
    # La misma cuenta en otro dispositivo recupera su canasta.
    otro = nuevo()
    otro.post("/api/cuenta/ingresar", json={"correo": correo_a, "clave": CLAVE}, headers=CSRF)
    assert otro.get("/api/cuenta/preferencias").json() == PREFS_A


def test_preferencias_se_reemplazan_y_se_limpian(nuevo):
    c = nuevo()
    registrar(c, correo_unico())
    c.put("/api/cuenta/preferencias", json=PREFS_A, headers=CSRF)
    r = c.put("/api/cuenta/preferencias", json={"canasta": ["Ajo", "Ajo", "  Cilantro  "], "alertas": {}}, headers=CSRF)
    assert r.json() == {"mercado": "mayorista", "canasta": ["Ajo", "Cilantro"], "alertas": {}}


@pytest.mark.parametrize("cuerpo", [
    {"canasta": ["x"] * 41},
    {"canasta": [""]},
    {"canasta": ["a" * 201]},
    {"alertas": {"Papa capira": {"umbral": 0, "activa": True}}},
    {"alertas": {"Papa capira": {"umbral": 500, "activa": True}}},
    {"mercado": "<script>"},
    {"usuario_id": 1},
])
def test_preferencias_validan_limites(nuevo, cuerpo):
    c = nuevo()
    registrar(c, correo_unico())
    assert c.put("/api/cuenta/preferencias", json=cuerpo, headers=CSRF).status_code == 422


# ------------------------------------------------------------ seguridad
def test_escrituras_exigen_cabecera_csrf(nuevo):
    c = nuevo()
    cuerpo = {"correo": correo_unico(), "clave": CLAVE, "acepta_datos": True}
    assert c.post("/api/cuenta/registro", json=cuerpo).status_code == 403
    registrar(c, correo_unico())
    assert c.put("/api/cuenta/preferencias", json=PREFS_B).status_code == 403
    assert c.post("/api/cuenta/salir").status_code == 403
    assert c.get("/api/cuenta/yo").status_code == 200          # la sesión sigue abierta


def test_bloqueo_tras_contraseñas_erroneas(nuevo):
    correo = correo_unico()
    registrar(nuevo(), correo)
    c = nuevo()
    for _ in range(10):
        assert c.post("/api/cuenta/ingresar", json={"correo": correo, "clave": "adivinando-123"}, headers=CSRF).status_code == 401
    bloqueado = c.post("/api/cuenta/ingresar", json={"correo": correo, "clave": CLAVE}, headers=CSRF)
    assert bloqueado.status_code == 429 and "retry-after" in bloqueado.headers


def test_limite_de_registros_por_ip(nuevo):
    c = nuevo()
    estados = [registrar(c, correo_unico()).status_code for _ in range(6)]
    assert estados[:5] == [201] * 5 and estados[5] == 429


def test_respuestas_de_cuenta_sin_cache(nuevo):
    c = nuevo()
    registrar(c, correo_unico())
    assert c.get("/api/cuenta/yo").headers["cache-control"] == "no-store"
    assert c.get("/api/cuenta/preferencias").headers["cache-control"] == "no-store"


def test_cookie_segura_en_produccion(tmp_path):
    from plazadata.config import Settings
    from plazadata.main import create_app
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'p.db'}", entorno="produccion", rutas_datos=()))
    with TestClient(app) as c:
        r = registrar(c, correo_unico())
        assert "secure" in r.headers["set-cookie"].lower()


# ------------------------------------------------------------ eliminar la cuenta
def test_eliminar_cuenta_pide_contraseña_y_borra_todo(nuevo, admin, cliente):
    c, correo = nuevo(), correo_unico()
    registrar(c, correo)
    c.put("/api/cuenta/preferencias", json=PREFS_A, headers=CSRF)
    assert c.post("/api/cuenta/eliminar", json={"clave": "incorrecta-000"}, headers=CSRF).status_code == 401
    assert c.post("/api/cuenta/eliminar", json={"clave": CLAVE}, headers=CSRF).status_code == 204
    assert c.get("/api/cuenta/yo").status_code == 401
    otro = nuevo()
    assert otro.post("/api/cuenta/ingresar", json={"correo": correo, "clave": CLAVE}, headers=CSRF).status_code == 401
    assert registrar(otro, correo).status_code == 201          # el correo queda libre otra vez


def test_resumen_admin_cuenta_registros(nuevo, cliente, admin):
    antes = cliente.get("/api/admin/resumen", headers=admin).json()["cuentas_registradas"]
    registrar(nuevo(), correo_unico())
    assert cliente.get("/api/admin/resumen", headers=admin).json()["cuentas_registradas"] == antes + 1

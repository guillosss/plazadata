"""Pruebas de «olvidé mi contraseña»: enlace de un solo uso, vencimiento, sesiones cerradas y nada que revele cuentas."""
import dataclasses
import smtplib
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from plazadata.config import Settings
from plazadata.correo import EnviadorCorreo, enlace_restablecer
from plazadata.services import ahora_utc

CSRF = {"X-PlazaData": "1"}
CLAVE = "clave-segura-123"
NUEVA = "otra-clave-segura-456"


class CorreoFalso:
    """Reemplaza el envío real: guarda lo que se habría enviado."""

    def __init__(self) -> None:
        self.enviados: list[tuple[str, str]] = []

    def enviar_recuperacion(self, destino: str, token: str, minutos: int) -> None:
        self.enviados.append((destino, token))


@pytest.fixture
def buzon(app, monkeypatch) -> CorreoFalso:
    falso = CorreoFalso()
    monkeypatch.setattr(app.state, "correo", falso)
    return falso


@pytest.fixture
def nuevo(app, cliente):
    clientes = []

    def crear() -> TestClient:
        c = TestClient(app)
        clientes.append(c)
        return c

    yield crear
    for c in clientes:
        c.close()


def correo_unico() -> str:
    return f"recupera-{uuid.uuid4().hex[:10]}@ejemplo.com"


def registrar(c: TestClient, direccion: str) -> None:
    r = c.post("/api/cuenta/registro", json={"correo": direccion, "clave": CLAVE, "acepta_datos": True}, headers=CSRF)
    assert r.status_code == 201


def pedir(c: TestClient, direccion: str):
    return c.post("/api/cuenta/recuperar", json={"correo": direccion}, headers=CSRF)


def restablecer(c: TestClient, token: str, clave: str = NUEVA):
    return c.post("/api/cuenta/restablecer", json={"token": token, "clave": clave}, headers=CSRF)


def ingresar(c: TestClient, direccion: str, clave: str):
    return c.post("/api/cuenta/ingresar", json={"correo": direccion, "clave": clave}, headers=CSRF)


def test_respuesta_igual_exista_o_no_la_cuenta(nuevo, buzon):
    c, correo = nuevo(), correo_unico()
    registrar(c, correo)
    existe, no_existe = pedir(nuevo(), correo.upper()), pedir(nuevo(), correo_unico())
    assert existe.status_code == no_existe.status_code == 202
    assert existe.json() == no_existe.json()
    assert [d for d, _ in buzon.enviados] == [correo]          # solo se envía a cuentas que existen


def test_restablecer_cambia_la_clave_y_cierra_sesiones(nuevo, buzon):
    sesion_abierta, correo = nuevo(), correo_unico()
    registrar(sesion_abierta, correo)
    assert sesion_abierta.get("/api/cuenta/yo").status_code == 200
    pedir(nuevo(), correo)
    r = restablecer(nuevo(), buzon.enviados[-1][1])
    assert r.status_code == 204
    assert sesion_abierta.get("/api/cuenta/yo").status_code == 401   # la sesión que tenía abierta ya no sirve
    assert ingresar(nuevo(), correo, CLAVE).status_code == 401
    assert ingresar(nuevo(), correo, NUEVA).status_code == 200


def test_enlace_sirve_una_sola_vez(nuevo, buzon):
    correo = correo_unico()
    registrar(nuevo(), correo)
    pedir(nuevo(), correo)
    token = buzon.enviados[-1][1]
    assert restablecer(nuevo(), token).status_code == 204
    assert restablecer(nuevo(), token, "tercera-clave-789").status_code == 400
    assert ingresar(nuevo(), correo, NUEVA).status_code == 200


def test_solo_sirve_el_ultimo_enlace(nuevo, buzon):
    correo = correo_unico()
    registrar(nuevo(), correo)
    pedir(nuevo(), correo)
    pedir(nuevo(), correo)
    viejo, ultimo = buzon.enviados[-2][1], buzon.enviados[-1][1]
    assert restablecer(nuevo(), viejo).status_code == 400
    assert restablecer(nuevo(), ultimo).status_code == 204


def test_enlace_vencido_no_sirve(app, nuevo, buzon, monkeypatch):
    correo = correo_unico()
    registrar(nuevo(), correo)
    pedir(nuevo(), correo)
    monkeypatch.setattr(app.state.cuentas, "_reloj", lambda: ahora_utc() + timedelta(minutes=31))
    assert restablecer(nuevo(), buzon.enviados[-1][1]).status_code == 400


@pytest.mark.parametrize("token", ["corto", "x" * 101, "a" * 30 + "<script>", "a" * 43])
def test_tokens_invalidos(nuevo, token):
    assert restablecer(nuevo(), token).status_code in (400, 422)


def test_clave_nueva_cumple_las_reglas(nuevo, buzon):
    correo = correo_unico()
    registrar(nuevo(), correo)
    pedir(nuevo(), correo)
    r = restablecer(nuevo(), buzon.enviados[-1][1], "corta")
    assert r.status_code == 422
    assert restablecer(nuevo(), buzon.enviados[-1][1]).status_code == 204   # el enlace no se gastó con el error


def test_exige_cabecera_csrf(nuevo):
    c = nuevo()
    assert c.post("/api/cuenta/recuperar", json={"correo": correo_unico()}).status_code == 403
    assert c.post("/api/cuenta/restablecer", json={"token": "a" * 43, "clave": NUEVA}).status_code == 403


def test_maximo_tres_correos_por_hora_a_la_misma_cuenta(nuevo, buzon):
    correo = correo_unico()
    registrar(nuevo(), correo)
    for _ in range(5):
        assert pedir(nuevo(), correo).status_code == 202
    assert len(buzon.enviados) == 3


def test_limite_por_ip(nuevo):
    c = nuevo()
    codigos = [pedir(c, correo_unico()).status_code for _ in range(6)]
    assert codigos[:5] == [202] * 5 and codigos[5] == 429


def test_eliminar_cuenta_borra_sus_enlaces(nuevo, buzon):
    c, correo = nuevo(), correo_unico()
    registrar(c, correo)
    pedir(nuevo(), correo)
    assert c.post("/api/cuenta/eliminar", json={"clave": CLAVE}, headers=CSRF).status_code == 204
    assert restablecer(nuevo(), buzon.enviados[-1][1]).status_code == 400


# ------------------------------------------------------------ enlace generado por el administrador
def test_admin_genera_enlace(app, nuevo, admin, monkeypatch):
    monkeypatch.setattr(app.state, "settings", dataclasses.replace(app.state.settings, url_publica="https://plazadata.test"))
    correo = correo_unico()
    registrar(nuevo(), correo)
    c = nuevo()
    assert c.post("/api/admin/enlace-recuperacion", json={"correo": correo}).status_code == 401
    r = c.post("/api/admin/enlace-recuperacion", json={"correo": correo}, headers=admin)
    assert r.status_code == 200 and r.headers["cache-control"].startswith("no-store")
    enlace = r.json()["enlace"]
    assert enlace.startswith("https://plazadata.test/#restablecer=")
    assert restablecer(nuevo(), enlace.split("=", 1)[1]).status_code == 204
    assert c.post("/api/admin/enlace-recuperacion", json={"correo": correo_unico()}, headers=admin).status_code == 404


def test_enlace_no_usa_la_cabecera_host(nuevo, buzon):
    """El enlace se arma con URL_PUBLICA, nunca con el Host que manda el cliente (evita robo del enlace)."""
    correo = correo_unico()
    registrar(nuevo(), correo)
    r = nuevo().post("/api/cuenta/recuperar", json={"correo": correo}, headers={**CSRF, "Host": "atacante.example"})
    assert r.status_code == 202 and "atacante" not in r.text
    assert enlace_restablecer("https://plazadata.test", "abc").startswith("https://plazadata.test/")


# ------------------------------------------------------------ envío del correo
def test_enviador_sin_smtp_no_envia_ni_registra_el_enlace_en_produccion(monkeypatch, caplog):
    enviados = []
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: enviados.append(a))
    s = Settings(entorno="produccion", url_publica="https://plazadata.test")
    EnviadorCorreo(s).enviar_recuperacion("a@b.co", "token-secreto-de-prueba", 30)
    assert not enviados and "token-secreto-de-prueba" not in caplog.text


def test_mensaje_del_correo(monkeypatch):
    s = Settings(url_publica="https://plazadata.test", smtp_host="smtp.test", smtp_remitente="PlazaData <no-responder@plazadata.test>")
    m = EnviadorCorreo(s)._mensaje("a@b.co", enlace_restablecer(s.url_publica, "tok"), 30)
    assert m["To"] == "a@b.co" and "30 minutos" in m.get_content() and "https://plazadata.test/#restablecer=tok" in m.get_content()


def test_settings_no_muestra_la_clave_smtp():
    assert "secreta" not in repr(Settings(smtp_clave="secreta"))

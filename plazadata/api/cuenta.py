"""Rutas de cuentas: registro, ingreso, cierre de sesión, perfil, preferencias, recuperación de contraseña
y eliminación de la cuenta.

- La sesión viaja en la cookie ``pd_sesion`` (``HttpOnly``, ``SameSite=Lax`` y ``Secure`` en producción):
  el JavaScript de la página no puede leerla, así que un XSS no la puede robar.
- Protección CSRF: toda escritura exige la cabecera ``X-PlazaData: 1``. Un formulario de otro sitio no puede
  enviar cabeceras propias, y sin CORS el navegador tampoco deja que un script de otro origen las añada.
"""
from __future__ import annotations

import hashlib
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ..cuentas import (DURACION_RECUPERACION, DURACION_SESION, CorreoYaRegistrado, CredencialesInvalidas,
                       CuentasService, EnlaceInvalido, SesionNueva)
from ..schemas import (EliminarCuentaIn, IngresoIn, PerfilIn, Preferencias, RecuperarIn, RegistroIn,
                       RestablecerIn, UsuarioOut)
from ..security import RateLimiter, huella_ip, ip_cliente, limitar

router = APIRouter(prefix="/api/cuenta", tags=["cuenta"])
log = logging.getLogger("plazadata.seguridad")

COOKIE_SESION = "pd_sesion"
CABECERA_CSRF = "x-plazadata"


def servicio_cuentas(request: Request) -> CuentasService:
    return request.app.state.cuentas


def exigir_cabecera_csrf(request: Request) -> None:
    if request.headers.get(CABECERA_CSRF) != "1":
        raise HTTPException(status_code=403, detail="Solicitud no permitida.")


def usuario_actual(request: Request, svc: CuentasService = Depends(servicio_cuentas)) -> int:
    """Dependencia: id del usuario con sesión válida, o 401."""
    usuario_id = svc.usuario_de_token(request.cookies.get(COOKIE_SESION))
    if usuario_id is None:
        raise HTTPException(status_code=401, detail="Inicia sesión para continuar.")
    return usuario_id


def _cookie(request: Request, respuesta: Response, sesion: SesionNueva) -> None:
    respuesta.set_cookie(COOKIE_SESION, sesion.token, max_age=int(DURACION_SESION.total_seconds()), httponly=True,
                         samesite="lax", secure=request.app.state.settings.es_produccion, path="/")


def _borrar_cookie(request: Request, respuesta: Response) -> None:
    respuesta.delete_cookie(COOKIE_SESION, path="/", httponly=True, samesite="lax",
                            secure=request.app.state.settings.es_produccion)


@router.post("/registro", status_code=201, response_model=UsuarioOut,
             dependencies=[Depends(exigir_cabecera_csrf), Depends(limitar("registro"))])
def registro(datos: RegistroIn, request: Request, response: Response,
             svc: CuentasService = Depends(servicio_cuentas)) -> UsuarioOut:
    try:
        sesion = svc.registrar(datos)
    except CorreoYaRegistrado as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    _cookie(request, response, sesion)
    log.info("cuenta_creada", extra={"ip": huella_ip(ip_cliente(request, request.app.state.settings.proxy_hops))})
    return sesion.usuario


@router.post("/ingresar", response_model=UsuarioOut, dependencies=[Depends(exigir_cabecera_csrf)])
def ingresar(datos: IngresoIn, request: Request, response: Response,
             svc: CuentasService = Depends(servicio_cuentas)) -> UsuarioOut:
    ip = ip_cliente(request, request.app.state.settings.proxy_hops)
    fallos: RateLimiter = request.app.state.limitadores["ingreso_fallos"]
    if fallos.bloqueado(ip):
        log.warning("ingreso_bloqueado", extra={"ip": huella_ip(ip)})
        raise HTTPException(status_code=429, detail="Demasiados intentos fallidos. Espera unos minutos.",
                            headers={"Retry-After": str(int(fallos.ventana_s))})
    try:
        sesion = svc.ingresar(datos.correo, datos.clave)
    except CredencialesInvalidas as e:
        fallos.permitir(ip)
        log.warning("ingreso_fallido", extra={"ip": huella_ip(ip)})
        raise HTTPException(status_code=401, detail=str(e)) from None
    _cookie(request, response, sesion)
    return sesion.usuario


MENSAJE_RECUPERAR = ("Si ese correo tiene una cuenta, te enviamos un enlace para crear una contraseña nueva. "
                     "Vence en 30 minutos. Revisa también la carpeta de spam.")


@router.post("/recuperar", status_code=202, dependencies=[Depends(exigir_cabecera_csrf), Depends(limitar("recuperar"))])
def recuperar(datos: RecuperarIn, request: Request, svc: CuentasService = Depends(servicio_cuentas)) -> dict[str, str]:
    """«Olvidé mi contraseña». Responde lo mismo exista o no la cuenta, para no revelar qué correos están registrados."""
    por_correo: RateLimiter = request.app.state.limitadores["recuperar_correo"]
    # Tope por correo (huella, no el correo): nadie puede llenarle el buzón a otra persona con solicitudes.
    if por_correo.permitir(hashlib.sha256(datos.correo.encode()).hexdigest()):
        enlace = svc.crear_enlace_recuperacion(datos.correo)
        if enlace is not None:
            request.app.state.correo.enviar_recuperacion(enlace.correo, enlace.token,
                                                         int(DURACION_RECUPERACION.total_seconds() // 60))
    log.info("recuperacion_solicitada", extra={"ip": huella_ip(ip_cliente(request, request.app.state.settings.proxy_hops))})
    return {"mensaje": MENSAJE_RECUPERAR}


@router.post("/restablecer", status_code=204, dependencies=[Depends(exigir_cabecera_csrf), Depends(limitar("restablecer"))])
def restablecer(datos: RestablecerIn, request: Request, svc: CuentasService = Depends(servicio_cuentas)) -> Response:
    """Crea la contraseña nueva con el enlace del correo. Cierra todas las sesiones abiertas de la cuenta."""
    ip = ip_cliente(request, request.app.state.settings.proxy_hops)
    try:
        svc.restablecer_clave(datos.token, datos.clave)
    except EnlaceInvalido as e:
        log.warning("restablecer_enlace_invalido", extra={"ip": huella_ip(ip)})
        raise HTTPException(status_code=400, detail=str(e)) from None
    log.info("clave_restablecida", extra={"ip": huella_ip(ip)})
    respuesta = Response(status_code=204)
    _borrar_cookie(request, respuesta)
    return respuesta


@router.post("/salir", status_code=204, dependencies=[Depends(exigir_cabecera_csrf)])
def salir(request: Request, svc: CuentasService = Depends(servicio_cuentas)) -> Response:
    svc.cerrar_sesion(request.cookies.get(COOKIE_SESION))
    respuesta = Response(status_code=204)
    _borrar_cookie(request, respuesta)
    return respuesta


@router.get("/yo", response_model=UsuarioOut)
def yo(usuario_id: int = Depends(usuario_actual), svc: CuentasService = Depends(servicio_cuentas)) -> UsuarioOut:
    perfil: Optional[UsuarioOut] = svc.perfil(usuario_id)
    if perfil is None:
        raise HTTPException(status_code=401, detail="Inicia sesión para continuar.")
    return perfil


@router.put("/perfil", response_model=UsuarioOut, dependencies=[Depends(exigir_cabecera_csrf), Depends(limitar("preferencias"))])
def actualizar_perfil(datos: PerfilIn, usuario_id: int = Depends(usuario_actual),
                      svc: CuentasService = Depends(servicio_cuentas)) -> UsuarioOut:
    """Cambia el nombre del restaurante (es el que aparece como autor en la comunidad)."""
    perfil = svc.actualizar_perfil(usuario_id, datos.nombre_restaurante)
    if perfil is None:
        raise HTTPException(status_code=401, detail="Inicia sesión para continuar.")
    return perfil


@router.get("/preferencias", response_model=Preferencias)
def leer_preferencias(usuario_id: int = Depends(usuario_actual), svc: CuentasService = Depends(servicio_cuentas)) -> Preferencias:
    return svc.leer_preferencias(usuario_id)


@router.put("/preferencias", response_model=Preferencias,
            dependencies=[Depends(exigir_cabecera_csrf), Depends(limitar("preferencias"))])
def guardar_preferencias(prefs: Preferencias, usuario_id: int = Depends(usuario_actual),
                         svc: CuentasService = Depends(servicio_cuentas)) -> Preferencias:
    return svc.guardar_preferencias(usuario_id, prefs)


@router.post("/eliminar", status_code=204, dependencies=[Depends(exigir_cabecera_csrf)])
def eliminar(datos: EliminarCuentaIn, request: Request, usuario_id: int = Depends(usuario_actual),
             svc: CuentasService = Depends(servicio_cuentas)) -> Response:
    ip = ip_cliente(request, request.app.state.settings.proxy_hops)
    fallos: RateLimiter = request.app.state.limitadores["ingreso_fallos"]
    if fallos.bloqueado(ip):
        raise HTTPException(status_code=429, detail="Demasiados intentos fallidos. Espera unos minutos.",
                            headers={"Retry-After": str(int(fallos.ventana_s))})
    try:
        svc.eliminar_cuenta(usuario_id, datos.clave)
    except CredencialesInvalidas as e:
        fallos.permitir(ip)
        raise HTTPException(status_code=401, detail=str(e)) from None
    log.info("cuenta_eliminada", extra={"ip": huella_ip(ip)})
    respuesta = Response(status_code=204)
    _borrar_cookie(request, respuesta)
    return respuesta

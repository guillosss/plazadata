"""Rutas de la comunidad de proveedores. Leer es libre; escribir exige sesión y la cabecera anti-CSRF."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from ..comunidad import (ComunidadService, FaltaNombreRestaurante, ProveedorDuplicado, ProveedorNoExiste,
                         ReporteNoPermitido)
from ..domain import CATEGORIAS_PROVEEDOR, MOTIVOS_REPORTE
from ..schemas import ProveedorDetalle, ProveedorIn, ProveedorOut, ReporteIn, ResenaIn
from ..security import limitar
from .cuenta import COOKIE_SESION, exigir_cabecera_csrf, servicio_cuentas, usuario_actual

router = APIRouter(prefix="/api/comunidad", tags=["comunidad"])
_escritura = [Depends(exigir_cabecera_csrf), Depends(limitar("comunidad"))]


def servicio_comunidad(request: Request) -> ComunidadService:
    return request.app.state.comunidad


def usuario_opcional(request: Request) -> Optional[int]:
    return servicio_cuentas(request).usuario_de_token(request.cookies.get(COOKIE_SESION))


@router.get("/opciones", dependencies=[Depends(limitar("lectura"))])
def opciones() -> dict:
    """Categorías de proveedor y motivos de reporte (listas cerradas)."""
    return {"categorias": [{"clave": k, "etiqueta": v} for k, v in CATEGORIAS_PROVEEDOR.items()],
            "motivos": [{"clave": k, "etiqueta": v} for k, v in MOTIVOS_REPORTE.items()]}


@router.get("/proveedores", response_model=List[ProveedorOut], response_model_exclude_none=True,
            dependencies=[Depends(limitar("lectura"))])
def listar(q: str = Query(default="", max_length=60), categoria: Optional[str] = Query(default=None, pattern="^[a-z_]{2,30}$"),
           orden: str = Query(default="mejor", pattern="^(mejor|mas_resenas|recientes|nombre)$"),
           svc: ComunidadService = Depends(servicio_comunidad)) -> List[ProveedorOut]:
    return svc.listar(q, categoria, orden)


@router.post("/proveedores", status_code=201, response_model=ProveedorOut, response_model_exclude_none=True,
             dependencies=_escritura)
def crear(datos: ProveedorIn, usuario_id: int = Depends(usuario_actual),
          svc: ComunidadService = Depends(servicio_comunidad)) -> ProveedorOut:
    try:
        return svc.crear_proveedor(datos, usuario_id)
    except ProveedorDuplicado as e:
        raise HTTPException(status_code=409, detail={"mensaje": str(e), "proveedor_id": e.existente_id}) from None
    except FaltaNombreRestaurante as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


@router.get("/proveedores/{proveedor_id}", response_model=ProveedorDetalle, response_model_exclude_none=True,
            dependencies=[Depends(limitar("lectura"))])
def detalle(proveedor_id: int, usuario_id: Optional[int] = Depends(usuario_opcional),
            svc: ComunidadService = Depends(servicio_comunidad)) -> ProveedorDetalle:
    try:
        return svc.detalle(proveedor_id, usuario_id)
    except ProveedorNoExiste as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@router.put("/proveedores/{proveedor_id}/mi-resena", response_model=ProveedorDetalle, response_model_exclude_none=True,
            dependencies=_escritura)
def guardar_resena(proveedor_id: int, datos: ResenaIn, usuario_id: int = Depends(usuario_actual),
                   svc: ComunidadService = Depends(servicio_comunidad)) -> ProveedorDetalle:
    try:
        return svc.guardar_resena(proveedor_id, usuario_id, datos)
    except ProveedorNoExiste as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except FaltaNombreRestaurante as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


@router.delete("/proveedores/{proveedor_id}/mi-resena", status_code=204, dependencies=_escritura)
def borrar_resena(proveedor_id: int, usuario_id: int = Depends(usuario_actual),
                  svc: ComunidadService = Depends(servicio_comunidad)) -> Response:
    if not svc.borrar_resena(proveedor_id, usuario_id):
        raise HTTPException(status_code=404, detail="No tienes una opinión sobre este proveedor.")
    return Response(status_code=204)


@router.post("/resenas/{resena_id}/reportar", status_code=204, dependencies=_escritura)
def reportar(resena_id: int, datos: ReporteIn, usuario_id: int = Depends(usuario_actual),
             svc: ComunidadService = Depends(servicio_comunidad)) -> Response:
    try:
        svc.reportar(resena_id, usuario_id, datos.motivo)
    except ProveedorNoExiste as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    except ReporteNoPermitido as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return Response(status_code=204)

"""Resumen privado e informes para el autor. Requiere la cabecera ``X-Admin-Key``."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ..informes import Informe
from ..schemas import ResumenUso
from ..security import requerir_admin
from ..services import UsoService
from .deps import servicio_uso

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(requerir_admin)])


@router.get("/resumen", response_model=ResumenUso)
def resumen(svc: UsoService = Depends(servicio_uso)) -> ResumenUso:
    """Usuarios por semana (indicador «uso semanal por piloto»), eventos y comentarios."""
    return svc.resumen()


@router.get("/informe", response_model=Informe)
def informe(request: Request) -> Informe:
    """Informe completo: actividad, retención, frecuencia, embudo, horarios, comunidad, datos y metas del piloto."""
    return request.app.state.informes.generar()


@router.post("/actualizar", status_code=202)
def actualizar(request: Request) -> dict[str, Any]:
    """Pide al DANE los últimos precios ahora mismo (en segundo plano)."""
    lanzada = request.app.state.actualizador.lanzar_manual()
    return {"lanzada": lanzada, "mensaje": "Actualización iniciada." if lanzada else "Ya hay una actualización en curso."}


@router.get("/opiniones-reportadas")
def opiniones_reportadas(request: Request) -> list[dict[str, Any]]:
    """Opiniones de la comunidad con reportes, para revisarlas."""
    filas = request.app.state.comunidad_repo.reportadas()
    return [{**f, "oculta": bool(f["oculta"]), "ultimo_reporte": str(f["ultimo_reporte"])[:16]} for f in filas]


@router.post("/opiniones/{resena_id}/{accion}", status_code=204)
def moderar(resena_id: int, accion: str, request: Request) -> Response:
    if accion not in ("ocultar", "restaurar"):
        raise HTTPException(status_code=404, detail="Acción no válida.")
    if not request.app.state.comunidad_repo.moderar(resena_id, ocultar=accion == "ocultar"):
        raise HTTPException(status_code=404, detail="La opinión no existe.")
    return Response(status_code=204)

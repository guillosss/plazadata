"""Páginas y archivos de la aplicación instalable."""
from __future__ import annotations

import html
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse

FECHA_LEGAL = "28 de noviembre de 2026"


@lru_cache(maxsize=4)
def _plantilla(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")


def _legal(request: Request, nombre: str) -> HTMLResponse:
    """Política y términos con el responsable y el contacto de la configuración (escapados: no se interpreta HTML)."""
    s = request.app.state.settings
    texto = (_plantilla(s.ruta_static / "legal" / nombre)
             .replace("{{RESPONSABLE}}", html.escape(s.responsable))
             .replace("{{CONTACTO}}", html.escape(s.contacto))
             .replace("{{FECHA}}", FECHA_LEGAL))
    return HTMLResponse(texto, headers={"Cache-Control": "no-cache"})

router = APIRouter(include_in_schema=False)


def _static(request: Request, nombre: str, **kw) -> FileResponse:
    return FileResponse(request.app.state.settings.ruta_static / nombre, **kw)


@router.get("/")
def panel(request: Request) -> FileResponse:
    return _static(request, "index.html", headers={"Cache-Control": "no-cache"})


@router.get("/admin")
def admin(request: Request) -> FileResponse:
    return _static(request, "admin.html")


@router.get("/privacidad")
def privacidad(request: Request) -> HTMLResponse:
    return _legal(request, "privacidad.html")


@router.get("/terminos")
def terminos(request: Request) -> HTMLResponse:
    return _legal(request, "terminos.html")


@router.get("/favicon.ico")
def favicon(request: Request) -> FileResponse:
    return _static(request, "icons/icon-192.png", media_type="image/png")


@router.get("/manifest.webmanifest")
def manifiesto(request: Request) -> FileResponse:
    return _static(request, "manifest.webmanifest", media_type="application/manifest+json")


@router.get("/sw.js")
def service_worker(request: Request) -> FileResponse:
    # Debe servirse desde la raíz para controlar toda la app, y sin caché para que las actualizaciones lleguen.
    return _static(request, "sw.js", media_type="text/javascript", headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

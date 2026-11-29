"""Configuración de la aplicación, leída únicamente de variables de entorno.

No hay secretos en el código: la clave de administrador y la URL de la base llegan por el entorno
(en local se puede usar un archivo ``.env``, que está en ``.gitignore``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

RAIZ: Path = Path(__file__).resolve().parent.parent
LARGO_MINIMO_CLAVE_ADMIN: int = 16


def cargar_dotenv() -> None:
    """Carga ``.env`` en desarrollo si ``python-dotenv`` está instalado (en producción no es necesario)."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # dependencia opcional
        return
    load_dotenv(RAIZ / ".env")


def normalizar_url_bd(url: str) -> str:
    """Render entrega ``postgres://`` o ``postgresql://``; SQLAlchemy necesita el nombre del driver."""
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg2://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url


def _numero(valor: str | None, defecto: float) -> float:
    try:
        return max(0.0, float(valor)) if valor not in (None, "") else defecto
    except ValueError:
        return defecto


@dataclass(frozen=True)
class Settings:
    """Valores de configuración inmutables. Se inyectan en ``create_app`` (facilita las pruebas)."""

    database_url: str = "sqlite:///sipsa.db"
    admin_key: str | None = None
    entorno: str = "desarrollo"
    #: Número de proxies de confianza delante de la app (0 = usar la IP de la conexión).
    proxy_hops: int = 0
    hosts_permitidos: tuple[str, ...] = ()
    log_level: str = "INFO"
    max_cuerpo_bytes: int = 16 * 1024      # cabe una canasta de 40 insumos con sus alertas
    ruta_static: Path = RAIZ / "static"
    rutas_datos: tuple[Path, ...] = field(default_factory=lambda: (
        RAIZ / "datos" / "sipsa_medellin.csv",
        RAIZ / "datos" / "sipsa_central_mayorista_2026.xlsx",
    ))
    #: Consultar el DANE al arrancar (en segundo plano). Apagado por defecto en las pruebas; encendido desde el entorno.
    actualizar_al_iniciar: bool = False
    #: Cada cuántas horas repetir la consulta mientras la app siga encendida (0 = solo al arrancar).
    actualizar_cada_horas: float = 24.0
    #: Quién responde por los datos y cómo contactarlo (aparecen en la política de datos y los términos).
    responsable: str = "el autor del proyecto PlazaData"
    contacto: str = "el correo de contacto del proyecto (sin configurar)"
    #: Dirección pública de la app, para armar los enlaces de recuperación de contraseña.
    #: Nunca se toma de la cabecera Host de la petición (un atacante podría cambiarla y recibir el enlace).
    url_publica: str = ""
    #: Servidor de correo (SMTP) para enviar los enlaces de recuperación. Sin él, el enlace se genera desde /admin.
    smtp_host: str = ""
    smtp_puerto: int = 587
    smtp_usuario: str = ""
    smtp_clave: str = field(default="", repr=False)
    smtp_remitente: str = ""

    @property
    def es_produccion(self) -> bool:
        return self.entorno.lower() in {"produccion", "production", "prod"}

    @property
    def correo_configurado(self) -> bool:
        return bool(self.smtp_host and self.smtp_remitente and self.url_publica)

    @property
    def admin_habilitado(self) -> bool:
        """El resumen privado solo se activa con una clave suficientemente larga."""
        return bool(self.admin_key) and len(self.admin_key or "") >= LARGO_MINIMO_CLAVE_ADMIN

    @classmethod
    def from_env(cls) -> "Settings":
        cargar_dotenv()
        hosts = tuple(h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip())
        try:
            hops = max(0, int(os.getenv("PROXY_HOPS", "0")))
        except ValueError:
            hops = 0
        try:
            puerto = int(os.getenv("SMTP_PUERTO", "587"))
        except ValueError:
            puerto = 587
        entorno = os.getenv("ENTORNO", "desarrollo")
        # Render define RENDER_EXTERNAL_URL con la dirección pública del servicio.
        url = (os.getenv("URL_PUBLICA") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
        if not url and entorno.lower() not in {"produccion", "production", "prod"}:
            url = "http://127.0.0.1:8000"
        return cls(
            database_url=normalizar_url_bd(os.getenv("DATABASE_URL", "sqlite:///sipsa.db")),
            admin_key=os.getenv("ADMIN_KEY") or None,
            entorno=entorno,
            proxy_hops=hops,
            hosts_permitidos=hosts,
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            actualizar_al_iniciar=os.getenv("ACTUALIZAR_DANE", "1").strip().lower() not in {"0", "no", "false"},
            actualizar_cada_horas=_numero(os.getenv("ACTUALIZAR_CADA_HORAS"), 24.0),
            responsable=os.getenv("RESPONSABLE") or cls.responsable,
            contacto=os.getenv("CONTACTO_CORREO") or cls.contacto,
            url_publica=url,
            smtp_host=os.getenv("SMTP_HOST", "").strip(),
            smtp_puerto=puerto,
            smtp_usuario=os.getenv("SMTP_USUARIO", "").strip(),
            smtp_clave=os.getenv("SMTP_CLAVE", ""),
            smtp_remitente=os.getenv("SMTP_REMITENTE", "").strip(),
        )

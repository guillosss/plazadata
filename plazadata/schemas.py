"""Contratos de entrada y salida de la API (Pydantic). Toda entrada externa se valida aquí."""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .domain import DOMINIO_DEMO, PREFIJO_CLIENTE_EJEMPLO

_PATRON_CLIENTE = r"^[A-Za-z0-9-]{8,64}$"


def limpiar_texto(valor: str, permitir_saltos: bool = False) -> str:
    """Quita caracteres de control e invisibles (que podrían ocultar contenido o romper registros) y normaliza."""
    valor = unicodedata.normalize("NFC", valor)
    permitidos = {"\n"} if permitir_saltos else set()
    limpio = "".join(c for c in valor if c in permitidos or unicodedata.category(c)[0] != "C")
    return re.sub(r"[ \t]+", " ", limpio).strip()


class _Entrada(BaseModel):
    # Rechaza campos desconocidos: el cliente no puede colar datos que no esperamos.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EventoIn(_Entrada):
    cliente: str = Field(pattern=_PATRON_CLIENTE, description="Identificador aleatorio del navegador")
    evento: str = Field(min_length=1, max_length=40, pattern=r"^[a-z_]+$")
    detalle: Optional[str] = Field(default=None, max_length=200)

    @field_validator("cliente")
    @classmethod
    def _no_ejemplo(cls, v: str) -> str:
        if v.startswith(PREFIJO_CLIENTE_EJEMPLO):
            raise ValueError("Identificador reservado")
        return v

    @field_validator("detalle")
    @classmethod
    def _limpiar_detalle(cls, v: Optional[str]) -> Optional[str]:
        return (limpiar_texto(v) or None) if v is not None else None


class ComentarioIn(_Entrada):
    cliente: str = Field(pattern=_PATRON_CLIENTE)
    pantalla: Optional[str] = Field(default=None, max_length=30, pattern=r"^[a-z_]+$")
    texto: str = Field(min_length=1, max_length=1000)

    @field_validator("texto")
    @classmethod
    def _limpiar_comentario(cls, v: str) -> str:
        limpio = limpiar_texto(v, permitir_saltos=True)
        if not limpio:
            raise ValueError("El comentario está vacío")
        return limpio


# ---------------------------------------------------------------- cuentas
_PATRON_CORREO = r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$"
LARGO_MINIMO_CLAVE: int = 10
LARGO_MAXIMO_CLAVE: int = 128      # tope: evita gastar CPU con claves enormes al calcular el hash


def _limpiar_correo(v: str) -> str:
    return v.strip().lower()


def _validar_clave(v: str) -> str:
    if len(v) < LARGO_MINIMO_CLAVE:
        raise ValueError(f"La contraseña debe tener al menos {LARGO_MINIMO_CLAVE} caracteres")
    if v.strip() != v or not v.strip():
        raise ValueError("La contraseña no puede empezar ni terminar con espacios")
    return v


class _EntradaCuenta(BaseModel):
    # Sin str_strip_whitespace: la contraseña se valida tal como la escribió la persona.
    model_config = ConfigDict(extra="forbid")


class RegistroIn(_EntradaCuenta):
    correo: str = Field(max_length=254, pattern=_PATRON_CORREO)
    clave: str = Field(max_length=LARGO_MAXIMO_CLAVE)
    nombre_restaurante: Optional[str] = Field(default=None, max_length=80)
    acepta_datos: bool = Field(description="Autorización de tratamiento de datos personales (Ley 1581 de 2012)")

    @field_validator("correo", mode="before")
    @classmethod
    def _correo(cls, v: object) -> object:
        return _limpiar_correo(v) if isinstance(v, str) else v

    @field_validator("correo")
    @classmethod
    def _no_demo(cls, v: str) -> str:
        if v.endswith("@" + DOMINIO_DEMO):
            raise ValueError("Ese dominio de correo está reservado")
        return v

    @field_validator("clave")
    @classmethod
    def _clave(cls, v: str) -> str:
        return _validar_clave(v)

    @field_validator("nombre_restaurante")
    @classmethod
    def _nombre(cls, v: Optional[str]) -> Optional[str]:
        return (limpiar_texto(v) or None) if v is not None else None

    @field_validator("acepta_datos")
    @classmethod
    def _acepta(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("Debes autorizar el tratamiento de datos para crear la cuenta")
        return v


class IngresoIn(_EntradaCuenta):
    correo: str = Field(max_length=254)
    clave: str = Field(min_length=1, max_length=LARGO_MAXIMO_CLAVE)

    @field_validator("correo", mode="before")
    @classmethod
    def _correo(cls, v: object) -> object:
        return _limpiar_correo(v) if isinstance(v, str) else v


class RecuperarIn(_EntradaCuenta):
    correo: str = Field(max_length=254, pattern=_PATRON_CORREO)

    @field_validator("correo", mode="before")
    @classmethod
    def _correo(cls, v: object) -> object:
        return _limpiar_correo(v) if isinstance(v, str) else v


class RestablecerIn(_EntradaCuenta):
    token: str = Field(min_length=20, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    clave: str = Field(max_length=LARGO_MAXIMO_CLAVE)

    @field_validator("clave")
    @classmethod
    def _clave(cls, v: str) -> str:
        return _validar_clave(v)


class EliminarCuentaIn(_EntradaCuenta):
    clave: str = Field(min_length=1, max_length=LARGO_MAXIMO_CLAVE)


class UsuarioOut(BaseModel):
    correo: str
    nombre_restaurante: Optional[str] = None
    creado_en: str


class AlertaPref(_Entrada):
    umbral: float = Field(ge=0.5, le=100)
    activa: bool


class Preferencias(_Entrada):
    """Canasta, alertas y mercado de una cuenta. Mismos límites que el panel aplica en el navegador."""
    mercado: str = Field(default="mayorista", pattern="^[a-z]{1,20}$")
    canasta: list[str] = Field(default_factory=list, max_length=40)
    alertas: dict[str, AlertaPref] = Field(default_factory=dict, max_length=60)

    @field_validator("canasta")
    @classmethod
    def _canasta(cls, v: list[str]) -> list[str]:
        limpios = [limpiar_texto(p) for p in v]
        if any(not p or len(p) > 200 for p in limpios):
            raise ValueError("Cada insumo debe tener entre 1 y 200 caracteres")
        return list(dict.fromkeys(limpios))      # sin repetidos, en el orden recibido

    @field_validator("alertas")
    @classmethod
    def _alertas(cls, v: dict[str, AlertaPref]) -> dict[str, AlertaPref]:
        limpias: dict[str, AlertaPref] = {}
        for k, a in v.items():
            nombre = limpiar_texto(k)
            if not nombre or len(nombre) > 200:
                raise ValueError("Cada insumo debe tener entre 1 y 200 caracteres")
            limpias[nombre] = a
        return limpias


# ---------------------------------------------------------------- comunidad de proveedores
_PATRON_CATEGORIA = r"^[a-z_]{2,30}$"


def _texto_corto(v: Optional[str]) -> Optional[str]:
    return (limpiar_texto(v) or None) if v is not None else None


class PerfilIn(_Entrada):
    nombre_restaurante: str = Field(min_length=2, max_length=80)

    @field_validator("nombre_restaurante")
    @classmethod
    def _nombre(cls, v: str) -> str:
        limpio = limpiar_texto(v)
        if len(limpio) < 2:
            raise ValueError("Escribe el nombre del restaurante")
        return limpio


class ProveedorIn(_Entrada):
    nombre: str = Field(min_length=2, max_length=80)
    categoria: str = Field(pattern=_PATRON_CATEGORIA)
    zona: Optional[str] = Field(default=None, max_length=80)

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, v: str) -> str:
        limpio = limpiar_texto(v)
        if len(limpio) < 2:
            raise ValueError("Escribe el nombre del proveedor")
        return limpio

    @field_validator("zona")
    @classmethod
    def _zona(cls, v: Optional[str]) -> Optional[str]:
        return _texto_corto(v)


class ResenaIn(_Entrada):
    estrellas: int = Field(ge=1, le=5)
    comentario: Optional[str] = Field(default=None, max_length=600)

    @field_validator("comentario")
    @classmethod
    def _comentario(cls, v: Optional[str]) -> Optional[str]:
        return (limpiar_texto(v, permitir_saltos=True) or None) if v is not None else None


class ReporteIn(_Entrada):
    motivo: str = Field(pattern=r"^[a-z_]{2,30}$")


class ProveedorOut(BaseModel):
    id: int
    nombre: str
    categoria: str
    categoria_etiqueta: str
    zona: Optional[str] = None
    promedio: Optional[float] = None
    resenas: int
    ejemplo: bool = False          # creado por las cuentas de datos de ejemplo (cargar_demo.py)


class ResenaOut(BaseModel):
    id: int
    autor: str
    estrellas: int
    comentario: Optional[str] = None
    fecha: str
    editada: bool
    es_mia: bool
    reportada_por_mi: bool
    oculta: bool = False


class ProveedorDetalle(BaseModel):
    proveedor: ProveedorOut
    distribucion: dict[str, int]
    resenas: list[ResenaOut]
    aviso: str


class Salud(BaseModel):
    estado: str
    ultima_fecha: Optional[str]
    filas: int


class MercadoOut(BaseModel):
    clave: str
    etiqueta: str
    ultima_fecha: str
    productos: int


class PrecioOut(BaseModel):
    producto: str
    categoria: str = "otros"
    disponible: bool
    mercado: str
    unidad: str
    unidad_codigo: str
    fecha: Optional[str] = None
    minimo: Optional[float] = None
    maximo: Optional[float] = None
    promedio: Optional[float] = None
    promedio_anterior: Optional[float] = None
    fecha_anterior: Optional[str] = None
    variacion_pct: Optional[float] = None
    desactualizado: Optional[bool] = None
    inusual: Optional[bool] = None           # variación atípica para este producto (detección de anomalías)
    variacion_tipica: Optional[float] = None  # mediana de |variación semanal| histórica


class PuntoHistorico(BaseModel):
    fecha: str
    promedio: float
    minimo: float
    maximo: float


class PuntoPronostico(BaseModel):
    fecha: str
    precio: float
    inferior: float
    superior: float


class PronosticoOut(BaseModel):
    """Pronóstico del modelo de IA y su precisión comprobada con las últimas semanas (backtesting)."""
    producto: str
    mercado: str
    modelo: str
    puntos: list[PuntoPronostico]
    nivel_confianza: int
    error_modelo: Optional[float]
    error_ingenuo: Optional[float]
    cobertura: Optional[float]
    pruebas: int
    veredicto: str                 # gana / empata / pierde frente al método ingenuo
    fecha_dato: str
    generado_en: str
    inusual: bool
    variacion_tipica: Optional[float]
    z: Optional[float]


class PrecioMercado(BaseModel):
    promedio: float
    fecha: str


class ComparacionOut(BaseModel):
    producto: str
    unidad: str
    mayorista: Optional[PrecioMercado]
    minorista: Optional[PrecioMercado]
    comparable: bool
    diferencia_pct: Optional[float]


class TopItem(BaseModel):
    posicion: int
    producto: str
    categoria: str
    categoria_etiqueta: str
    unidad: str
    promedio: float
    minimo: float
    maximo: float
    promedio_anterior: Optional[float] = None
    variacion_pct: Optional[float] = None


class TopOut(BaseModel):
    mercado: str
    criterio: str
    categoria: Optional[str] = None
    fecha: Optional[str]
    nota: str
    items: list[TopItem]


class EstadoDatos(BaseModel):
    ultima_fecha_datos: Optional[str]
    actualizando: bool
    ultimo_estado: Optional[str]
    ultima_verificacion: Optional[str]


class SemanaUso(BaseModel):
    semana_desde: str
    usuarios: int
    aperturas: int


class EventoConteo(BaseModel):
    evento: str
    n: int


class UsuarioUso(BaseModel):
    cliente: str
    primer_uso: str
    ultimo_uso: str
    dias_activos: int
    semanas_activas: int
    eventos: int


class ComentarioOut(BaseModel):
    fecha: str
    pantalla: Optional[str]
    texto: str


class ResumenUso(BaseModel):
    usuarios_unicos: int
    cuentas_registradas: int = 0
    eventos_total: int
    por_semana: list[SemanaUso]
    por_evento: list[EventoConteo]
    por_usuario: list[UsuarioUso]
    comentarios: list[ComentarioOut]
    nota: str

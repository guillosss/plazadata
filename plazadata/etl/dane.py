"""Cliente del servicio web oficial del DANE (SOAP), con reintentos y análisis de XML endurecido.

Notas verificadas en nov-2026:
  * Hay que llamar por https: con http el servidor redirige y la petición deja de ser SOAP.
  * Los campos terminan en «Kg» pero son PRECIOS por kilo (coinciden con el tablero del DANE).
  * ``fechaIni`` es el sábado en que empieza la semana; la base usa el viernes de cierre (fechaIni + 6 días).
"""
from __future__ import annotations

import logging
import random
import ssl
import time
from typing import Any, Callable, Sequence
from urllib.parse import urlparse, urlunparse

import pandas as pd

log = logging.getLogger("plazadata.dane")

URL_SERVICIO: str = "https://appweb.dane.gov.co/sipsaWS/SrvSipsaUpraBeanService"
BINDING: str = "{http://servicios.sipsa.co.gov.dane/}SrvSipsaUpraPortBinding"
FUENTES: tuple[str, ...] = ("Medellín, Central Mayorista de Antioquia", 'Medellín, Plaza Minorista "José María Villa"')
CAMPOS_REQUERIDOS: frozenset[str] = frozenset({"artiNombre", "fuenNombre", "fechaIni", "promedioKg", "minimoKg", "maximoKg"})


class ErrorServicioDane(RuntimeError):
    """El servicio del DANE no respondió correctamente tras agotar los reintentos."""


#: Únicos servidores de los que se aceptan documentos (el WSDL del DANE importa su esquema XSD desde el mismo servidor).
HOSTS_PERMITIDOS: frozenset[str] = frozenset({"appweb.dane.gov.co"})


def url_segura(url: str) -> str:
    """Solo deja descargar documentos del DANE y siempre por https.

    El WSDL publica su esquema como ``http://appweb.dane.gov.co:80/...?xsd=1``: se reescribe a https (sin puerto)
    y se rechaza cualquier otro servidor, para que un documento manipulado no haga que la app descargue de otro lado.
    """
    partes = urlparse(str(url))
    host = (partes.hostname or "").lower()
    if partes.scheme not in ("http", "https") or host not in HOSTS_PERMITIDOS:
        raise ValueError(f"Referencia externa no permitida: {url}")
    return urlunparse(("https", host, partes.path, partes.params, partes.query, ""))


def contexto_tls_compatible() -> ssl.SSLContext:
    """TLS para servidores con configuración antigua (algunos del Estado cortan el saludo con OpenSSL 3).

    Se sigue verificando el certificado y el nombre del servidor; solo se acepta TLS 1.2 o superior. Lo que se relaja
    es el nivel de seguridad de los cifrados (SECLEVEL=1) y se permite la renegociación «legacy» del servidor.
    """
    ctx = ssl.create_default_context()                       # verifica certificado y nombre del host
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    ctx.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
    return ctx


def _sesion_compatible() -> Any:
    import requests
    from requests.adapters import HTTPAdapter

    class AdaptadorTls(HTTPAdapter):
        def init_poolmanager(self, *args: Any, **kwargs: Any) -> Any:
            kwargs["ssl_context"] = contexto_tls_compatible()
            return super().init_poolmanager(*args, **kwargs)

        def proxy_manager_for(self, *args: Any, **kwargs: Any) -> Any:
            kwargs["ssl_context"] = contexto_tls_compatible()
            return super().proxy_manager_for(*args, **kwargs)

    sesion = requests.Session()
    for host in HOSTS_PERMITIDOS:
        sesion.mount(f"https://{host}", AdaptadorTls())
    return sesion


def es_error_tls(exc: BaseException) -> bool:
    """¿El fallo fue en el saludo TLS? (se revisa toda la cadena de causas)."""
    actual: BaseException | None = exc
    while actual is not None:
        if isinstance(actual, ssl.SSLError) or "SSLError" in type(actual).__name__ or "SSL" in str(actual)[:200]:
            return True
        actual = actual.__cause__ or actual.__context__
    return False


def _llamada_soap(url: str, binding: str, timeout_s: int, timeout_operacion_s: int,
                  compatible: bool = False) -> list[dict[str, Any]]:
    """Llamada real con zeep. Se importa aquí para que la API web no dependa de zeep."""
    from zeep import Client, Settings
    from zeep.helpers import serialize_object
    from zeep.transports import Transport

    class TransporteDane(Transport):
        """Todo documento (WSDL y esquemas importados) pasa por ``url_segura`` antes de descargarse."""
        def load(self, url):  # type: ignore[override]
            return super().load(url_segura(url))

    # Análisis de XML endurecido: sin DTD ni entidades (previene XXE y «billion laughs»). Las referencias externas se
    # permiten solo porque TransporteDane las limita al servidor del DANE por https.
    ajustes = Settings(strict=True, forbid_dtd=True, forbid_entities=True, forbid_external=False)
    transporte = TransporteDane(timeout=timeout_s, operation_timeout=timeout_operacion_s,
                                session=_sesion_compatible() if compatible else None)
    cliente = Client(url + "?WSDL", transport=transporte, settings=ajustes)
    servicio = cliente.create_service(binding, url)     # fuerza https en lugar de la dirección http que publica el WSDL
    return serialize_object(servicio.promediosSipsaSemanaMadr())


class DaneClient:
    """Obtiene los precios semanales con reintentos exponenciales.

    ``llamada`` y ``dormir`` son inyectables para probar la lógica de reintentos sin red.
    """

    def __init__(self, url: str = URL_SERVICIO, binding: str = BINDING, reintentos: int = 3, espera_base_s: float = 2.0,
                 timeout_s: int = 60, timeout_operacion_s: int = 900,
                 llamada: Callable[[str, str, int, int], list[dict[str, Any]]] = _llamada_soap,
                 dormir: Callable[[float], None] = time.sleep) -> None:
        if not url.lower().startswith("https://"):
            raise ValueError("El servicio del DANE debe consultarse por https")
        self.url, self.binding = url, binding
        self.reintentos, self.espera_base_s = max(1, reintentos), espera_base_s
        self.timeout_s, self.timeout_operacion_s = timeout_s, timeout_operacion_s
        self._llamada, self._dormir = llamada, dormir

    def obtener_semanal(self) -> list[dict[str, Any]]:
        ultimo: Exception | None = None
        compatible = False
        for intento in range(1, self.reintentos + 1):
            try:
                extra = {"compatible": True} if compatible else {}
                registros = self._llamada(self.url, self.binding, self.timeout_s, self.timeout_operacion_s, **extra)
                validar_registros(registros)
                log.info("dane_respuesta", extra={"registros": len(registros), "intento": intento})
                return registros
            except Exception as exc:   # se registra y se reintenta; al agotar los intentos se propaga con contexto
                ultimo = exc
                log.warning("dane_fallo", extra={"intento": intento, "de": self.reintentos, "tls_compatible": compatible,
                                                 "error": f"{type(exc).__name__}: {exc}"[:300]})
                if not compatible and es_error_tls(exc):      # el servidor cortó el saludo TLS: se reintenta en modo compatible
                    compatible = True
                    log.warning("dane_reintento_tls_compatible")
                if intento < self.reintentos:
                    self._dormir(self.espera_base_s * (2 ** (intento - 1)) + random.uniform(0, 1))   # nosec B311: variación de espera, no criptografía
        raise ErrorServicioDane(f"El servicio del DANE falló tras {self.reintentos} intentos") from ultimo


def validar_registros(registros: Any) -> None:
    """Comprueba la forma de la respuesta antes de usarla (no se confía en datos externos)."""
    if not isinstance(registros, list) or not registros:
        raise ValueError("La respuesta del DANE está vacía o no es una lista")
    primero = registros[0]
    if not isinstance(primero, dict) or not CAMPOS_REQUERIDOS.issubset(primero.keys()):
        raise ValueError("La respuesta del DANE no tiene los campos esperados")


def a_dataframe(registros: Sequence[dict[str, Any]], fuentes: Sequence[str] = FUENTES) -> pd.DataFrame:
    """Convierte los registros del servicio a las columnas que usa el ETL, solo para las fuentes pedidas."""
    df = pd.DataFrame(registros)
    df = df[df["fuenNombre"].isin(list(fuentes))].copy()
    inicio = pd.to_datetime(df["fechaIni"].astype(str).str[:10], errors="coerce")
    return pd.DataFrame({
        "FECHA": inicio + pd.Timedelta(days=6),
        "FUENTE": df["fuenNombre"].astype(str), "ARTÍCULO": df["artiNombre"].astype(str),
        "PROMEDIO": df["promedioKg"], "MÍNIMO": df["minimoKg"], "MÁXIMO": df["maximoKg"],
    })

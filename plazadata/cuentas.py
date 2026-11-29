"""Cuentas de usuario: registro, ingreso, sesiones y preferencias por usuario.

Decisiones de seguridad (ver ``docs/ARQUITECTURA_Y_SEGURIDAD.md``):
- Contraseñas con Argon2id (``argon2-cffi``). Nunca se guarda ni se registra la contraseña.
- La sesión es un token aleatorio de 256 bits en una cookie ``HttpOnly``; en la base solo se guarda su huella SHA-256.
- Ingreso con correo inexistente y con contraseña errónea responden igual y tardan lo mismo (no revela qué correos existen).
- Recuperación de contraseña: enlace aleatorio de 256 bits, de un solo uso, que vence a los 30 minutos; se guarda
  solo su huella. Al usarlo se cierran todas las sesiones abiertas de la cuenta.
"""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from .domain import MERCADOS
from .repositories import CuentasRepository
from .schemas import AlertaPref, Preferencias, RegistroIn, UsuarioOut

DURACION_SESION = timedelta(days=30)
DURACION_RECUPERACION = timedelta(minutes=30)
LARGO_MAXIMO_TOKEN = 100


class ErrorCuenta(Exception):
    """Error esperable de una operación de cuentas."""


class CorreoYaRegistrado(ErrorCuenta):
    pass


class CredencialesInvalidas(ErrorCuenta):
    pass


class EnlaceInvalido(ErrorCuenta):
    pass


@dataclass(frozen=True)
class EnlaceRecuperacion:
    correo: str
    token: str
    expira_en: datetime


def huella_token(token: str) -> str:
    """Lo que se guarda en la base en lugar del token de sesión."""
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class SesionNueva:
    token: str
    expira_en: datetime
    usuario: UsuarioOut


class CuentasService:
    def __init__(self, repo: CuentasRepository, reloj: Callable[[], datetime],
                 hasher: Optional[PasswordHasher] = None) -> None:
        self._repo = repo
        self._reloj = reloj
        self._ph = hasher or PasswordHasher()               # Argon2id con los parámetros recomendados por la librería
        self._hash_senuelo = self._ph.hash(secrets.token_urlsafe(16))   # para igualar tiempos cuando el correo no existe

    @staticmethod
    def _salida(u: dict) -> UsuarioOut:
        return UsuarioOut(correo=u["correo"], nombre_restaurante=u["nombre_restaurante"], creado_en=str(u["creado_en"])[:10])

    def _abrir_sesion(self, usuario: dict) -> SesionNueva:
        ahora = self._reloj()
        token = secrets.token_urlsafe(32)
        expira = ahora + DURACION_SESION
        self._repo.crear_sesion(huella_token(token), usuario["id"], ahora, expira)
        self._repo.marcar_ingreso(usuario["id"], ahora)
        return SesionNueva(token=token, expira_en=expira, usuario=self._salida(usuario))

    # ------------------------------------------------------------ registro e ingreso
    def registrar(self, datos: RegistroIn) -> SesionNueva:
        usuario_id = self._repo.crear_usuario(datos.correo, datos.nombre_restaurante, self._ph.hash(datos.clave), self._reloj())
        if usuario_id is None:
            raise CorreoYaRegistrado("Ya existe una cuenta con ese correo.")
        return self._abrir_sesion(self._repo.usuario_por_id(usuario_id))

    def ingresar(self, correo: str, clave: str) -> SesionNueva:
        usuario = self._repo.usuario_por_correo(correo)
        try:
            self._ph.verify(usuario["hash_clave"] if usuario else self._hash_senuelo, clave)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            raise CredencialesInvalidas("Correo o contraseña incorrectos.") from None
        if usuario is None:                                  # la clave coincidió con el señuelo: imposible en la práctica
            raise CredencialesInvalidas("Correo o contraseña incorrectos.")
        if self._ph.check_needs_rehash(usuario["hash_clave"]):   # si cambian los parámetros recomendados, se actualiza el hash
            self._repo.actualizar_hash(usuario["id"], self._ph.hash(clave))
        return self._abrir_sesion(usuario)

    # ------------------------------------------------------------ sesiones
    def usuario_de_token(self, token: Optional[str]) -> Optional[int]:
        if not token or len(token) > 100:
            return None
        return self._repo.usuario_de_sesion(huella_token(token), self._reloj())

    def cerrar_sesion(self, token: Optional[str]) -> None:
        if token and len(token) <= 100:
            self._repo.eliminar_sesion(huella_token(token))

    def perfil(self, usuario_id: int) -> Optional[UsuarioOut]:
        u = self._repo.usuario_por_id(usuario_id)
        return self._salida(u) if u else None

    def nombre_restaurante(self, usuario_id: int) -> Optional[str]:
        u = self._repo.usuario_por_id(usuario_id)
        return u["nombre_restaurante"] if u else None

    def actualizar_perfil(self, usuario_id: int, nombre_restaurante: str) -> Optional[UsuarioOut]:
        self._repo.actualizar_nombre(usuario_id, nombre_restaurante)
        return self.perfil(usuario_id)

    def eliminar_cuenta(self, usuario_id: int, clave: str) -> None:
        """Pide la contraseña otra vez: una sesión olvidada abierta no basta para borrar la cuenta."""
        u = self._repo.usuario_por_id(usuario_id)
        try:
            self._ph.verify(u["hash_clave"] if u else self._hash_senuelo, clave)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            raise CredencialesInvalidas("Contraseña incorrecta.") from None
        self._repo.eliminar_usuario(usuario_id)

    # ------------------------------------------------------------ recuperación de contraseña
    def crear_enlace_recuperacion(self, correo: str) -> Optional[EnlaceRecuperacion]:
        """Crea un enlace para el correo, o ``None`` si no hay cuenta (la API responde igual en ambos casos)."""
        usuario = self._repo.usuario_por_correo(correo)
        if usuario is None:
            return None
        ahora = self._reloj()
        token = secrets.token_urlsafe(32)
        expira = ahora + DURACION_RECUPERACION
        self._repo.crear_recuperacion(huella_token(token), usuario["id"], ahora, expira)
        return EnlaceRecuperacion(correo=usuario["correo"], token=token, expira_en=expira)

    def restablecer_clave(self, token: str, clave_nueva: str) -> None:
        """Cambia la contraseña con un enlace válido. La clave ya viene validada por el esquema de entrada."""
        if not token or len(token) > LARGO_MAXIMO_TOKEN:
            raise EnlaceInvalido("El enlace no es válido o ya venció. Pide uno nuevo.")
        if self._repo.restablecer_clave(huella_token(token), self._ph.hash(clave_nueva), self._reloj()) is None:
            raise EnlaceInvalido("El enlace no es válido o ya venció. Pide uno nuevo.")

    # ------------------------------------------------------------ preferencias
    def leer_preferencias(self, usuario_id: int) -> Preferencias:
        mercado, canasta, alertas = self._repo.leer_preferencias(usuario_id)
        return Preferencias(mercado=mercado if mercado in MERCADOS else "mayorista", canasta=canasta,
                            alertas={p: AlertaPref(umbral=u, activa=a) for p, (u, a) in alertas.items()})

    def guardar_preferencias(self, usuario_id: int, prefs: Preferencias) -> Preferencias:
        mercado = prefs.mercado if prefs.mercado in MERCADOS else "mayorista"
        self._repo.guardar_preferencias(usuario_id, mercado, prefs.canasta,
                                        {p: (a.umbral, a.activa) for p, a in prefs.alertas.items()})
        return self.leer_preferencias(usuario_id)

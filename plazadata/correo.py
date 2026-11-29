"""Envío de correos (por ahora, solo el enlace para recuperar la contraseña).

- Se usa SMTP con TLS (STARTTLS en el puerto 587, o TLS directo en el 465) y el certificado del servidor se verifica.
- El envío corre en un hilo aparte: la respuesta a «olvidé mi contraseña» tarda lo mismo exista o no la cuenta,
  y una falla del servidor de correo no se le muestra a quien la pidió.
- Nunca se registra el enlace en los logs de producción. En desarrollo, sin SMTP, se registra para poder probar.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
import threading
from email.message import EmailMessage
from urllib.parse import quote

from .config import Settings

log = logging.getLogger("plazadata.correo")


def enlace_restablecer(url_publica: str, token: str) -> str:
    # El token va después de «#»: el navegador no lo envía al servidor ni lo guarda en logs de acceso.
    return f"{url_publica}/#restablecer={quote(token, safe='')}"


class EnviadorCorreo:
    def __init__(self, settings: Settings) -> None:
        self._s = settings

    @property
    def configurado(self) -> bool:
        return self._s.correo_configurado

    def enviar_recuperacion(self, destino: str, token: str, minutos: int) -> None:
        """Programa el envío y regresa enseguida."""
        if not self._s.url_publica:
            log.warning("recuperacion_sin_url_publica")
            return
        enlace = enlace_restablecer(self._s.url_publica, token)
        if not self.configurado:
            if self._s.es_produccion:
                log.warning("recuperacion_sin_correo")      # el autor puede generar el enlace desde /admin
            else:
                log.warning("recuperacion_enlace_desarrollo", extra={"enlace": enlace})
            return
        threading.Thread(target=self._enviar, args=(destino, enlace, minutos), daemon=True).start()

    def _mensaje(self, destino: str, enlace: str, minutos: int) -> EmailMessage:
        m = EmailMessage()
        m["Subject"] = "Crea una contraseña nueva para PlazaData"
        m["From"] = self._s.smtp_remitente
        m["To"] = destino
        m.set_content(
            "Hola:\n\n"
            "Recibimos una solicitud para cambiar la contraseña de tu cuenta de PlazaData.\n"
            f"Para crear una nueva, abre este enlace (vence en {minutos} minutos y sirve una sola vez):\n\n"
            f"{enlace}\n\n"
            "Si no fuiste tú, ignora este correo: tu contraseña no cambia.\n\n"
            "PlazaData\n"
        )
        return m

    def _enviar(self, destino: str, enlace: str, minutos: int) -> None:
        s = self._s
        contexto = ssl.create_default_context()
        try:
            if s.smtp_puerto == 465:
                servidor: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_puerto, timeout=15, context=contexto)
            else:
                servidor = smtplib.SMTP(s.smtp_host, s.smtp_puerto, timeout=15)
                servidor.starttls(context=contexto)
            with servidor:
                if s.smtp_usuario:
                    servidor.login(s.smtp_usuario, s.smtp_clave)
                servidor.send_message(self._mensaje(destino, enlace, minutos))
            log.info("recuperacion_correo_enviado")
        except (smtplib.SMTPException, OSError) as e:
            log.error("recuperacion_correo_fallo", extra={"error": type(e).__name__})

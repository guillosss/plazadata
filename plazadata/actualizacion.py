"""Actualización automática de precios desde el servicio web del DANE (SIPSA).

- Al arrancar la aplicación se lanza en segundo plano: la app responde de inmediato con los datos que ya tiene
  y, cuando el DANE contesta, carga las semanas nuevas (la carga es idempotente: no duplica filas).
- Mientras la app siga encendida, se repite cada ``cada_horas`` horas.
- Cada ejecución queda registrada en la tabla ``actualizacion`` (estado, filas, última semana, error).
- Si el DANE no responde, la app sigue funcionando con los datos anteriores y el error queda registrado.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

from .repositories import fecha_iso

log = logging.getLogger("plazadata.actualizacion")


@dataclass(frozen=True)
class EstadoActualizacion:
    ultima_fecha_datos: Optional[str]
    actualizando: bool
    ultimo_estado: Optional[str]
    ultima_verificacion: Optional[str]      # cuándo terminó la última consulta exitosa al DANE (UTC)
    ultimo_error: Optional[str]


class ActualizacionRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def ultima_fecha_precios(self) -> Optional[str]:
        with self._engine.connect() as con:
            v = con.execute(text("SELECT MAX(fecha) FROM precio_semanal")).scalar()
        return fecha_iso(v) if v else None

    def semanas_despues_de(self, fecha: Optional[str]) -> int:
        with self._engine.connect() as con:
            if fecha is None:
                return int(con.execute(text("SELECT COUNT(DISTINCT fecha) FROM precio_semanal")).scalar() or 0)
            return int(con.execute(text("SELECT COUNT(DISTINCT fecha) FROM precio_semanal WHERE fecha > :f"),
                                   {"f": fecha}).scalar() or 0)

    def iniciar(self, origen: str, ahora: datetime) -> int:
        with self._engine.begin() as con:
            con.execute(text("INSERT INTO actualizacion (origen, iniciada_en, estado) VALUES (:o, :t, 'en_curso')"),
                        {"o": origen, "t": ahora})
            return int(con.execute(text("SELECT MAX(id) FROM actualizacion")).scalar())

    def terminar(self, id_: int, ahora: datetime, estado: str, filas: Optional[int] = None,
                 ultima_fecha: Optional[str] = None, semanas_nuevas: Optional[int] = None, mensaje: Optional[str] = None) -> None:
        with self._engine.begin() as con:
            con.execute(text("""
                UPDATE actualizacion SET terminada_en = :t, estado = :e, filas = :f, ultima_fecha = :u,
                       semanas_nuevas = :s, mensaje = :m WHERE id = :i
            """), {"t": ahora, "e": estado, "f": filas, "u": ultima_fecha, "s": semanas_nuevas, "m": mensaje, "i": id_})

    def marcar_interrumpidas(self, ahora: datetime) -> None:
        """Las que quedaron «en curso» porque el proceso se apagó a mitad de camino."""
        with self._engine.begin() as con:
            con.execute(text("UPDATE actualizacion SET estado = 'interrumpida', terminada_en = :t WHERE estado = 'en_curso'"),
                        {"t": ahora})

    def historial(self, limite: int = 20) -> list[dict[str, Any]]:
        with self._engine.connect() as con:
            filas = con.execute(text("""
                SELECT origen, iniciada_en, terminada_en, estado, filas, ultima_fecha, semanas_nuevas, mensaje
                FROM actualizacion ORDER BY id DESC LIMIT :n
            """), {"n": limite}).mappings().fetchall()
        return [dict(f) for f in filas]

    def ultima(self, estado: Optional[str] = None) -> Optional[dict[str, Any]]:
        sql = "SELECT estado, terminada_en, mensaje FROM actualizacion"
        if estado:
            sql += " WHERE estado = :e"
        sql += " ORDER BY id DESC LIMIT 1"
        with self._engine.connect() as con:
            f = con.execute(text(sql), {"e": estado} if estado else {}).mappings().fetchone()
        return dict(f) if f else None


def _obtener_del_dane() -> Any:
    """Llamada real al DANE. Se importa aquí para que las pruebas no necesiten red ni zeep."""
    from .etl.dane import DaneClient
    return DaneClient().obtener_semanal()


class ActualizadorDane:
    """Ejecuta la actualización una vez a la vez (si ya hay una en curso, no lanza otra)."""

    def __init__(self, engine: Engine, reloj: Callable[[], datetime],
                 obtener: Optional[Callable[[], Any]] = None) -> None:
        self._engine = engine
        self._repo = ActualizacionRepository(engine)
        self._reloj = reloj
        self._obtener = obtener
        self._candado = threading.Lock()
        self._parar = threading.Event()
        self._hilo: Optional[threading.Thread] = None

    @property
    def repo(self) -> ActualizacionRepository:
        return self._repo

    @property
    def actualizando(self) -> bool:
        return self._candado.locked()

    def ejecutar(self, origen: str) -> Optional[str]:
        """Consulta el DANE y carga lo nuevo. Devuelve el estado final, o ``None`` si ya había una en curso."""
        if not self._candado.acquire(blocking=False):
            return None
        from .etl.dane import a_dataframe
        from .etl.load import cargar
        from .etl.transform import transformar
        id_ = self._repo.iniciar(origen, self._reloj())
        try:
            antes = self._repo.ultima_fecha_precios()
            df = a_dataframe((self._obtener or _obtener_del_dane)())
            if df.empty:
                raise ValueError("El DANE no devolvió registros de Medellín")
            datos, _informe = transformar(df)
            filas = cargar(self._engine, datos)
            despues = self._repo.ultima_fecha_precios()
            nuevas = self._repo.semanas_despues_de(antes)
            self._repo.terminar(id_, self._reloj(), "ok", filas=filas, ultima_fecha=despues, semanas_nuevas=nuevas)
            log.info("actualizacion_ok", extra={"origen": origen, "filas": filas, "ultima_fecha": despues, "semanas_nuevas": nuevas})
            return "ok"
        except Exception as exc:     # la app debe seguir funcionando con los datos que ya tiene
            mensaje = f"{type(exc).__name__}: {exc}"[:300]
            self._repo.terminar(id_, self._reloj(), "error", mensaje=mensaje)
            log.warning("actualizacion_error", extra={"origen": origen, "error": mensaje})
            return "error"
        finally:
            self._candado.release()

    def estado(self) -> EstadoActualizacion:
        ultima = self._repo.ultima()
        ok = self._repo.ultima("ok")
        return EstadoActualizacion(
            ultima_fecha_datos=self._repo.ultima_fecha_precios(),
            actualizando=self.actualizando,
            ultimo_estado=ultima["estado"] if ultima else None,
            ultima_verificacion=str(ok["terminada_en"])[:19] if ok and ok["terminada_en"] else None,
            ultimo_error=ultima["mensaje"] if ultima and ultima["estado"] == "error" else None,
        )

    # ------------------------------------------------------------ segundo plano
    def iniciar_en_segundo_plano(self, cada_horas: float) -> None:
        self._repo.marcar_interrumpidas(self._reloj())

        def bucle() -> None:
            self.ejecutar("arranque")
            while cada_horas > 0 and not self._parar.wait(cada_horas * 3600):
                self.ejecutar("programada")

        self._hilo = threading.Thread(target=bucle, name="actualizacion-dane", daemon=True)
        self._hilo.start()

    def lanzar_manual(self) -> bool:
        """Lanza una actualización en otro hilo. ``False`` si ya hay una en curso."""
        if self.actualizando:
            return False
        threading.Thread(target=self.ejecutar, args=("manual",), name="actualizacion-manual", daemon=True).start()
        return True

    def detener(self) -> None:
        self._parar.set()

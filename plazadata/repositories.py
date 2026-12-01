"""Capa de acceso a datos. Aquí vive TODO el SQL, siempre con parámetros enlazados (sin concatenar entradas)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional, Sequence

from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.engine import Engine

from .domain import PATRON_CORREO_DEMO, PREFIJO_CLIENTE_EJEMPLO


def fecha_iso(valor: Any) -> str:
    """SQLite devuelve texto y PostgreSQL un ``date``: se unifica a ``AAAA-MM-DD``."""
    return str(valor)[:10]


def escapar_like(texto: str) -> str:
    """Neutraliza los comodines de LIKE (``%`` y ``_``) para que la búsqueda sea literal."""
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class PreciosRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def hay_datos(self) -> bool:
        with self._engine.connect() as con:
            return (con.execute(text("SELECT COUNT(*) FROM precio_semanal")).scalar() or 0) > 0

    def resumen(self) -> tuple[Optional[str], int]:
        with self._engine.connect() as con:
            ultima = con.execute(text("SELECT MAX(fecha) FROM precio_semanal")).scalar()
            filas = con.execute(text("SELECT COUNT(*) FROM precio_semanal")).scalar() or 0
        return (fecha_iso(ultima) if ultima else None, int(filas))

    def resumen_mercado(self, patron: str) -> tuple[Optional[str], int]:
        """Última fecha y número de productos de un mercado."""
        sql = text("""
            SELECT MAX(ps.fecha), COUNT(DISTINCT ps.producto_id)
            FROM precio_semanal ps JOIN mercado me ON me.id = ps.mercado_id WHERE me.nombre LIKE :patron
        """)
        with self._engine.connect() as con:
            fila = con.execute(sql, {"patron": patron}).fetchone()
        if not fila or not fila[0]:
            return (None, 0)
        return (fecha_iso(fila[0]), int(fila[1]))

    def buscar_productos(self, consulta: str, limite: int, patron_mercado: Optional[str] = None) -> list[str]:
        params: dict[str, Any] = {"q": f"%{escapar_like(consulta.lower())}%", "n": limite}
        sql = "SELECT DISTINCT p.nombre FROM producto p"
        if patron_mercado:
            params["patron"] = patron_mercado
            sql += (" JOIN precio_semanal ps ON ps.producto_id = p.id"
                    " JOIN mercado me ON me.id = ps.mercado_id AND me.nombre LIKE :patron")
        sql += " WHERE LOWER(p.nombre) LIKE :q ESCAPE '\\' ORDER BY p.nombre LIMIT :n"
        with self._engine.connect() as con:
            return [f[0] for f in con.execute(text(sql), params).fetchall()]

    def ultimos_dos(self, productos: Sequence[str], patron_mercado: str) -> dict[str, list[tuple[str, float, float, float]]]:
        """Las dos semanas más recientes de cada producto, en UNA consulta (evita el problema N+1).

        Devuelve ``{producto: [(fecha, mínimo, máximo, promedio), ...]}`` de más reciente a más antigua.
        """
        if not productos:
            return {}
        sql = text("""
            SELECT nombre, fecha, precio_minimo, precio_maximo, precio_promedio FROM (
                SELECT p.nombre AS nombre, ps.fecha AS fecha, ps.precio_minimo AS precio_minimo,
                       ps.precio_maximo AS precio_maximo, ps.precio_promedio AS precio_promedio,
                       ROW_NUMBER() OVER (PARTITION BY ps.producto_id ORDER BY ps.fecha DESC) AS orden
                FROM precio_semanal ps
                JOIN producto p ON p.id = ps.producto_id
                JOIN mercado me ON me.id = ps.mercado_id
                WHERE p.nombre IN :nombres AND me.nombre LIKE :patron
            ) t WHERE orden <= 2 ORDER BY nombre, fecha DESC
        """).bindparams(bindparam("nombres", expanding=True))
        salida: dict[str, list[tuple[str, float, float, float]]] = {}
        with self._engine.connect() as con:
            for nombre, fecha, minimo, maximo, promedio in con.execute(sql, {"nombres": list(productos), "patron": patron_mercado}):
                salida.setdefault(nombre, []).append((fecha_iso(fecha), float(minimo), float(maximo), float(promedio)))
        return salida

    def ultimas_dos_de_mercado(self, patron_mercado: str) -> dict[str, list[tuple[str, float, float, float]]]:
        """Las dos semanas más recientes de TODOS los productos de un mercado (para el Top 10), en una consulta."""
        sql = text("""
            SELECT nombre, fecha, precio_minimo, precio_maximo, precio_promedio FROM (
                SELECT p.nombre AS nombre, ps.fecha AS fecha, ps.precio_minimo AS precio_minimo,
                       ps.precio_maximo AS precio_maximo, ps.precio_promedio AS precio_promedio,
                       ROW_NUMBER() OVER (PARTITION BY ps.producto_id ORDER BY ps.fecha DESC) AS orden
                FROM precio_semanal ps
                JOIN producto p ON p.id = ps.producto_id
                JOIN mercado me ON me.id = ps.mercado_id
                WHERE me.nombre LIKE :patron
            ) t WHERE orden <= 2 ORDER BY nombre, fecha DESC
        """)
        salida: dict[str, list[tuple[str, float, float, float]]] = {}
        with self._engine.connect() as con:
            for nombre, fecha, minimo, maximo, promedio in con.execute(sql, {"patron": patron_mercado}):
                salida.setdefault(nombre, []).append((fecha_iso(fecha), float(minimo), float(maximo), float(promedio)))
        return salida

    def historico(self, producto: str, patron_mercado: str, semanas: int) -> list[tuple[str, float, float, float]]:
        """Últimas ``semanas`` con dato, en orden cronológico: ``(fecha, promedio, mínimo, máximo)``."""
        sql = text("""
            SELECT ps.fecha, ps.precio_promedio, ps.precio_minimo, ps.precio_maximo
            FROM precio_semanal ps JOIN producto p ON p.id = ps.producto_id JOIN mercado me ON me.id = ps.mercado_id
            WHERE p.nombre = :producto AND me.nombre LIKE :patron ORDER BY ps.fecha DESC LIMIT :semanas
        """)
        with self._engine.connect() as con:
            filas = con.execute(sql, {"producto": producto, "patron": patron_mercado, "semanas": semanas}).fetchall()
        return [(fecha_iso(f[0]), float(f[1]), float(f[2]), float(f[3])) for f in reversed(filas)]


class UsoRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def insertar_evento(self, cliente: str, evento: str, detalle: Optional[str], creado_en: datetime) -> None:
        with self._engine.begin() as con:
            con.execute(text("INSERT INTO evento_uso (cliente, evento, detalle, creado_en) VALUES (:c, :e, :d, :t)"),
                        {"c": cliente, "e": evento, "d": detalle, "t": creado_en})

    def insertar_comentario(self, cliente: str, pantalla: Optional[str], texto: str, creado_en: datetime) -> None:
        with self._engine.begin() as con:
            con.execute(text("INSERT INTO comentario (cliente, pantalla, texto, creado_en) VALUES (:c, :p, :x, :t)"),
                        {"c": cliente, "p": pantalla, "x": texto, "t": creado_en})

    def eventos(self, con_ejemplo: bool = False) -> list[tuple[str, str, Any]]:
        filtro = "" if con_ejemplo else " WHERE cliente NOT LIKE :e"
        with self._engine.connect() as con:
            return [(f[0], f[1], f[2]) for f in con.execute(
                text(f"SELECT cliente, evento, creado_en FROM evento_uso{filtro} ORDER BY creado_en"),  # nosec B608: filtro fijo
                {"e": PREFIJO_CLIENTE_EJEMPLO + "%"})]

    def comentarios(self, limite: int = 200) -> list[tuple[Optional[str], str, Any]]:
        with self._engine.connect() as con:
            return [(f[0], f[1], f[2]) for f in con.execute(
                text("SELECT pantalla, texto, creado_en FROM comentario ORDER BY creado_en DESC LIMIT :n"), {"n": limite})]


class CuentasRepository:
    """Usuarios, sesiones y preferencias (canasta y alertas) de cada cuenta.

    Todas las consultas filtran por ``usuario_id``: un usuario nunca puede leer ni modificar datos de otro.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    # ------------------------------------------------------------ usuarios
    def crear_usuario(self, correo: str, nombre: Optional[str], hash_clave: str, ahora: datetime) -> Optional[int]:
        """Crea el usuario y devuelve su id, o ``None`` si el correo ya existe."""
        try:
            with self._engine.begin() as con:
                con.execute(text("""
                    INSERT INTO usuario (correo, nombre_restaurante, hash_clave, mercado, acepta_datos_en, creado_en)
                    VALUES (:c, :n, :h, 'mayorista', :t, :t)
                """), {"c": correo, "n": nombre, "h": hash_clave, "t": ahora})
                # Sin RETURNING, para no depender de la versión de SQLite instalada.
                return int(con.execute(text("SELECT id FROM usuario WHERE correo = :c"), {"c": correo}).scalar())
        except IntegrityError:
            return None

    def usuario_por_correo(self, correo: str) -> Optional[dict[str, Any]]:
        with self._engine.connect() as con:
            f = con.execute(text("SELECT id, correo, nombre_restaurante, hash_clave, creado_en FROM usuario WHERE correo = :c"),
                            {"c": correo}).mappings().fetchone()
        return dict(f) if f else None

    def usuario_por_id(self, usuario_id: int) -> Optional[dict[str, Any]]:
        with self._engine.connect() as con:
            f = con.execute(text("SELECT id, correo, nombre_restaurante, hash_clave, creado_en FROM usuario WHERE id = :i"),
                            {"i": usuario_id}).mappings().fetchone()
        return dict(f) if f else None

    def actualizar_hash(self, usuario_id: int, hash_clave: str) -> None:
        with self._engine.begin() as con:
            con.execute(text("UPDATE usuario SET hash_clave = :h WHERE id = :i"), {"h": hash_clave, "i": usuario_id})

    def marcar_ingreso(self, usuario_id: int, ahora: datetime) -> None:
        with self._engine.begin() as con:
            con.execute(text("UPDATE usuario SET ultimo_ingreso = :t WHERE id = :i"), {"t": ahora, "i": usuario_id})

    def actualizar_nombre(self, usuario_id: int, nombre: str) -> None:
        with self._engine.begin() as con:
            con.execute(text("UPDATE usuario SET nombre_restaurante = :n WHERE id = :i"), {"n": nombre, "i": usuario_id})

    def eliminar_usuario(self, usuario_id: int) -> None:
        """Borra la cuenta y todo lo asociado (derecho de supresión). No depende de ON DELETE CASCADE."""
        with self._engine.begin() as con:
            # Comunidad: sus opiniones y reportes se borran; los proveedores que agregó quedan, sin autor.
            con.execute(text("DELETE FROM reporte_resena WHERE usuario_id = :i"), {"i": usuario_id})
            con.execute(text("DELETE FROM reporte_resena WHERE resena_id IN (SELECT id FROM resena WHERE usuario_id = :i)"), {"i": usuario_id})
            con.execute(text("DELETE FROM resena WHERE usuario_id = :i"), {"i": usuario_id})
            con.execute(text("UPDATE proveedor SET creado_por = NULL WHERE creado_por = :i"), {"i": usuario_id})
            for tabla in ("sesion", "recuperacion_clave", "canasta_item", "alerta"):
                con.execute(text(f"DELETE FROM {tabla} WHERE usuario_id = :i"), {"i": usuario_id})   # nosec B608: nombres fijos del código
            con.execute(text("DELETE FROM usuario WHERE id = :i"), {"i": usuario_id})

    def contar_usuarios(self) -> int:
        with self._engine.connect() as con:
            return int(con.execute(text("SELECT COUNT(*) FROM usuario WHERE correo NOT LIKE :d"), {"d": PATRON_CORREO_DEMO}).scalar() or 0)

    # ------------------------------------------------------------ sesiones
    def crear_sesion(self, huella: str, usuario_id: int, ahora: datetime, expira: datetime) -> None:
        with self._engine.begin() as con:
            con.execute(text("DELETE FROM sesion WHERE expira_en < :t"), {"t": ahora})      # limpieza de sesiones vencidas
            con.execute(text("INSERT INTO sesion (huella_token, usuario_id, creada_en, expira_en) VALUES (:h, :u, :t, :e)"),
                        {"h": huella, "u": usuario_id, "t": ahora, "e": expira})

    def usuario_de_sesion(self, huella: str, ahora: datetime) -> Optional[int]:
        with self._engine.connect() as con:
            fila = con.execute(text("SELECT usuario_id FROM sesion WHERE huella_token = :h AND expira_en > :t"),
                               {"h": huella, "t": ahora}).fetchone()
        return int(fila[0]) if fila else None

    def eliminar_sesion(self, huella: str) -> None:
        with self._engine.begin() as con:
            con.execute(text("DELETE FROM sesion WHERE huella_token = :h"), {"h": huella})

    def eliminar_sesiones_de(self, usuario_id: int) -> None:
        with self._engine.begin() as con:
            con.execute(text("DELETE FROM sesion WHERE usuario_id = :u"), {"u": usuario_id})

    # ------------------------------------------------------------ recuperación de contraseña
    def crear_recuperacion(self, huella: str, usuario_id: int, ahora: datetime, expira: datetime) -> None:
        """Guarda un enlace nuevo y anula los anteriores del mismo usuario: solo sirve el último."""
        with self._engine.begin() as con:
            con.execute(text("DELETE FROM recuperacion_clave WHERE expira_en < :t OR usuario_id = :u"), {"t": ahora, "u": usuario_id})
            con.execute(text("INSERT INTO recuperacion_clave (huella_token, usuario_id, creada_en, expira_en) VALUES (:h, :u, :t, :e)"),
                        {"h": huella, "u": usuario_id, "t": ahora, "e": expira})

    def restablecer_clave(self, huella: str, nuevo_hash: str, ahora: datetime) -> Optional[int]:
        """Usa el enlace (una sola vez), cambia la contraseña y cierra todas las sesiones. Todo o nada.

        El UPDATE con ``usada_en IS NULL`` marca el enlace en la misma instrucción que lo valida: si llegan dos
        peticiones a la vez con el mismo enlace, solo una lo consigue.
        """
        with self._engine.begin() as con:
            marcado = con.execute(text("""
                UPDATE recuperacion_clave SET usada_en = :t
                WHERE huella_token = :h AND usada_en IS NULL AND expira_en > :t
            """), {"h": huella, "t": ahora})
            if marcado.rowcount != 1:
                return None
            usuario_id = int(con.execute(text("SELECT usuario_id FROM recuperacion_clave WHERE huella_token = :h"),
                                         {"h": huella}).scalar())
            con.execute(text("UPDATE usuario SET hash_clave = :x WHERE id = :u"), {"x": nuevo_hash, "u": usuario_id})
            con.execute(text("DELETE FROM sesion WHERE usuario_id = :u"), {"u": usuario_id})
            con.execute(text("DELETE FROM recuperacion_clave WHERE usuario_id = :u"), {"u": usuario_id})
            return usuario_id

    # ------------------------------------------------------------ preferencias
    def leer_preferencias(self, usuario_id: int) -> tuple[str, list[str], dict[str, tuple[float, bool]]]:
        with self._engine.connect() as con:
            mercado = con.execute(text("SELECT mercado FROM usuario WHERE id = :u"), {"u": usuario_id}).scalar() or "mayorista"
            canasta = [f[0] for f in con.execute(
                text("SELECT producto FROM canasta_item WHERE usuario_id = :u ORDER BY orden"), {"u": usuario_id})]
            alertas = {f[0]: (float(f[1]), bool(f[2])) for f in con.execute(
                text("SELECT producto, umbral, activa FROM alerta WHERE usuario_id = :u"), {"u": usuario_id})}
        return mercado, canasta, alertas

    def guardar_preferencias(self, usuario_id: int, mercado: str, canasta: Sequence[str],
                             alertas: dict[str, tuple[float, bool]]) -> None:
        """Reemplaza las preferencias completas en una sola transacción (todo o nada)."""
        with self._engine.begin() as con:
            con.execute(text("UPDATE usuario SET mercado = :m WHERE id = :u"), {"m": mercado, "u": usuario_id})
            con.execute(text("DELETE FROM canasta_item WHERE usuario_id = :u"), {"u": usuario_id})
            con.execute(text("DELETE FROM alerta WHERE usuario_id = :u"), {"u": usuario_id})
            if canasta:
                con.execute(text("INSERT INTO canasta_item (usuario_id, producto, orden) VALUES (:u, :p, :o)"),
                            [{"u": usuario_id, "p": p, "o": i} for i, p in enumerate(canasta)])
            if alertas:
                con.execute(text("INSERT INTO alerta (usuario_id, producto, umbral, activa) VALUES (:u, :p, :x, :a)"),
                            [{"u": usuario_id, "p": p, "x": umbral, "a": 1 if activa else 0} for p, (umbral, activa) in alertas.items()])

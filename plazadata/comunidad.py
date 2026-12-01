"""Comunidad de proveedores: los restaurantes califican (1 a 5 estrellas) y comentan a sus proveedores.

Reglas:
- Leer es libre; publicar exige una cuenta con el nombre del restaurante, que aparece como autor de la opinión.
- Cada restaurante tiene UNA opinión por proveedor (puede editarla o borrarla).
- Las opiniones son de cada restaurante: PlazaData no las verifica ni las respalda (se muestra un aviso).
- Cualquier restaurante puede reportar una opinión; con ``REPORTES_PARA_OCULTAR`` reportes se oculta
  hasta que el administrador la revise.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from .domain import CATEGORIAS_PROVEEDOR, MOTIVOS_REPORTE, PATRON_CORREO_DEMO, REPORTES_PARA_OCULTAR, ErrorDominio, nombre_clave
from .repositories import escapar_like
from .schemas import ProveedorDetalle, ProveedorIn, ProveedorOut, ResenaIn, ResenaOut

AVISO = ("Las calificaciones y los comentarios son opiniones de cada restaurante, que responde por lo que publica. "
         "PlazaData no los verifica ni los respalda.")
# Se repiten las expresiones (y no los alias) porque PostgreSQL no admite alias dentro de expresiones del ORDER BY.
_PROM, _N = "AVG(r.estrellas * 1.0)", "COUNT(r.id)"
ORDENES: dict[str, str] = {
    "mejor": f"CASE WHEN {_PROM} IS NULL THEN 1 ELSE 0 END, {_PROM} DESC, {_N} DESC, p.nombre",
    "mas_resenas": f"{_N} DESC, CASE WHEN {_PROM} IS NULL THEN 1 ELSE 0 END, {_PROM} DESC, p.nombre",
    "recientes": "p.creado_en DESC, p.id DESC",
    "nombre": "p.nombre",
}


class ProveedorNoExiste(ErrorDominio):
    pass


class ProveedorDuplicado(ErrorDominio):
    def __init__(self, existente_id: int) -> None:
        super().__init__("Ese proveedor ya está en la comunidad.")
        self.existente_id = existente_id


class FaltaNombreRestaurante(ErrorDominio):
    pass


class ReporteNoPermitido(ErrorDominio):
    pass


class ComunidadRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    _SELECT_PROVEEDOR = """
        SELECT p.id, p.nombre, p.categoria, p.zona, p.creado_en,
               COUNT(r.id) AS n, AVG(r.estrellas * 1.0) AS promedio,
               MAX(CASE WHEN uc.correo LIKE :demo THEN 1 ELSE 0 END) AS ejemplo
        FROM proveedor p LEFT JOIN resena r ON r.proveedor_id = p.id AND r.oculta = 0
             LEFT JOIN usuario uc ON uc.id = p.creado_por
    """

    def listar(self, q: str, categoria: Optional[str], orden: str, limite: int) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"n": limite, "demo": PATRON_CORREO_DEMO}
        donde = []
        if q:
            donde.append("p.nombre_clave LIKE :q ESCAPE '\\'")
            params["q"] = f"%{escapar_like(nombre_clave(q))}%"
        if categoria:
            donde.append("p.categoria = :c")
            params["c"] = categoria
        sql = self._SELECT_PROVEEDOR + (" WHERE " + " AND ".join(donde) if donde else "")
        sql += f" GROUP BY p.id, p.nombre, p.categoria, p.zona, p.creado_en ORDER BY {ORDENES[orden]} LIMIT :n"   # nosec B608: orden de lista cerrada
        with self._engine.connect() as con:
            return [dict(f) for f in con.execute(text(sql), params).mappings()]

    def proveedor(self, proveedor_id: int) -> Optional[dict[str, Any]]:
        sql = self._SELECT_PROVEEDOR + " WHERE p.id = :i GROUP BY p.id, p.nombre, p.categoria, p.zona, p.creado_en"
        with self._engine.connect() as con:
            f = con.execute(text(sql), {"i": proveedor_id, "demo": PATRON_CORREO_DEMO}).mappings().fetchone()
        return dict(f) if f else None

    def id_por_clave(self, clave: str) -> Optional[int]:
        with self._engine.connect() as con:
            v = con.execute(text("SELECT id FROM proveedor WHERE nombre_clave = :k"), {"k": clave}).scalar()
        return int(v) if v is not None else None

    def crear(self, nombre: str, clave: str, categoria: str, zona: Optional[str], usuario_id: int, ahora: datetime) -> Optional[int]:
        try:
            with self._engine.begin() as con:
                con.execute(text("""INSERT INTO proveedor (nombre, nombre_clave, categoria, zona, creado_por, creado_en)
                                    VALUES (:n, :k, :c, :z, :u, :t)"""),
                            {"n": nombre, "k": clave, "c": categoria, "z": zona, "u": usuario_id, "t": ahora})
                return int(con.execute(text("SELECT id FROM proveedor WHERE nombre_clave = :k"), {"k": clave}).scalar())
        except IntegrityError:
            return None

    def resenas(self, proveedor_id: int, usuario_id: Optional[int]) -> list[dict[str, Any]]:
        """Opiniones visibles del proveedor, más la propia aunque esté oculta (para que el autor sepa su estado)."""
        sql = text("""
            SELECT r.id, r.estrellas, r.comentario, r.creado_en, r.actualizado_en, r.oculta, r.usuario_id,
                   u.nombre_restaurante AS autor,
                   EXISTS (SELECT 1 FROM reporte_resena rr WHERE rr.resena_id = r.id AND rr.usuario_id = :u) AS reportada
            FROM resena r JOIN usuario u ON u.id = r.usuario_id
            WHERE r.proveedor_id = :p AND (r.oculta = 0 OR r.usuario_id = :u)
            ORDER BY r.actualizado_en DESC
        """)
        with self._engine.connect() as con:
            return [dict(f) for f in con.execute(sql, {"p": proveedor_id, "u": usuario_id or -1}).mappings()]

    def distribucion(self, proveedor_id: int) -> dict[int, int]:
        with self._engine.connect() as con:
            filas = con.execute(text("SELECT estrellas, COUNT(*) FROM resena WHERE proveedor_id = :p AND oculta = 0 GROUP BY estrellas"),
                                {"p": proveedor_id}).fetchall()
        return {int(e): int(n) for e, n in filas}

    def guardar_resena(self, proveedor_id: int, usuario_id: int, estrellas: int, comentario: Optional[str], ahora: datetime) -> None:
        with self._engine.begin() as con:
            existe = con.execute(text("SELECT id FROM resena WHERE proveedor_id = :p AND usuario_id = :u"),
                                 {"p": proveedor_id, "u": usuario_id}).scalar()
            if existe:
                # Al editarla se quitan los reportes anteriores y vuelve a ser visible: el texto cambió.
                con.execute(text("DELETE FROM reporte_resena WHERE resena_id = :r"), {"r": existe})
                con.execute(text("UPDATE resena SET estrellas = :e, comentario = :c, actualizado_en = :t, oculta = 0 WHERE id = :r"),
                            {"e": estrellas, "c": comentario, "t": ahora, "r": existe})
            else:
                con.execute(text("""INSERT INTO resena (proveedor_id, usuario_id, estrellas, comentario, creado_en, actualizado_en, oculta)
                                    VALUES (:p, :u, :e, :c, :t, :t, 0)"""),
                            {"p": proveedor_id, "u": usuario_id, "e": estrellas, "c": comentario, "t": ahora})

    def borrar_resena(self, proveedor_id: int, usuario_id: int) -> bool:
        with self._engine.begin() as con:
            rid = con.execute(text("SELECT id FROM resena WHERE proveedor_id = :p AND usuario_id = :u"),
                              {"p": proveedor_id, "u": usuario_id}).scalar()
            if not rid:
                return False
            con.execute(text("DELETE FROM reporte_resena WHERE resena_id = :r"), {"r": rid})
            con.execute(text("DELETE FROM resena WHERE id = :r"), {"r": rid})
            return True

    def autor_de_resena(self, resena_id: int) -> Optional[int]:
        with self._engine.connect() as con:
            v = con.execute(text("SELECT usuario_id FROM resena WHERE id = :r"), {"r": resena_id}).scalar()
        return int(v) if v is not None else None

    def reportar(self, resena_id: int, usuario_id: int, motivo: str, ahora: datetime, umbral: int) -> int:
        """Registra el reporte (uno por restaurante) y oculta la opinión si llega al umbral. Devuelve el total."""
        with self._engine.begin() as con:
            ya = con.execute(text("SELECT 1 FROM reporte_resena WHERE resena_id = :r AND usuario_id = :u"),
                             {"r": resena_id, "u": usuario_id}).scalar()
            if not ya:
                con.execute(text("INSERT INTO reporte_resena (resena_id, usuario_id, motivo, creado_en) VALUES (:r, :u, :m, :t)"),
                            {"r": resena_id, "u": usuario_id, "m": motivo, "t": ahora})
            total = int(con.execute(text("SELECT COUNT(*) FROM reporte_resena WHERE resena_id = :r"), {"r": resena_id}).scalar())
            if total >= umbral:
                con.execute(text("UPDATE resena SET oculta = 1 WHERE id = :r"), {"r": resena_id})
            return total

    # ------------------------------------------------------------ moderación (administrador)
    def reportadas(self) -> list[dict[str, Any]]:
        sql = text("""
            SELECT r.id, p.nombre AS proveedor, u.nombre_restaurante AS autor, r.estrellas, r.comentario, r.oculta,
                   COUNT(rr.usuario_id) AS reportes, MAX(rr.creado_en) AS ultimo_reporte
            FROM resena r JOIN reporte_resena rr ON rr.resena_id = r.id
            JOIN proveedor p ON p.id = r.proveedor_id JOIN usuario u ON u.id = r.usuario_id
            GROUP BY r.id, p.nombre, u.nombre_restaurante, r.estrellas, r.comentario, r.oculta
            ORDER BY r.oculta DESC, reportes DESC
        """)
        with self._engine.connect() as con:
            filas = [dict(f) for f in con.execute(sql).mappings()]
            for f in filas:
                f["motivos"] = [m for (m,) in con.execute(
                    text("SELECT DISTINCT motivo FROM reporte_resena WHERE resena_id = :r"), {"r": f["id"]})]
        return filas

    def moderar(self, resena_id: int, ocultar: bool) -> bool:
        with self._engine.begin() as con:
            n = con.execute(text("UPDATE resena SET oculta = :o WHERE id = :r"), {"o": 1 if ocultar else 0, "r": resena_id}).rowcount
            if n and not ocultar:      # restaurarla = el administrador la revisó: se archivan sus reportes
                con.execute(text("DELETE FROM reporte_resena WHERE resena_id = :r"), {"r": resena_id})
        return bool(n)

    # ------------------------------------------------------------ métricas para los informes
    def ranking(self, con_ejemplo: bool = False) -> list[dict[str, Any]]:
        """Todos los proveedores con su calificación: promedio, opiniones, % de 5 estrellas y % de 1–2 estrellas."""
        sql = """
            SELECT p.nombre, p.categoria, p.zona, COUNT(r.id) AS n, AVG(r.estrellas * 1.0) AS promedio,
                   SUM(CASE WHEN r.estrellas = 5 THEN 1 ELSE 0 END) AS cinco,
                   SUM(CASE WHEN r.estrellas <= 2 THEN 1 ELSE 0 END) AS bajas,
                   MAX(CASE WHEN uc.correo LIKE :demo THEN 1 ELSE 0 END) AS ejemplo
            FROM proveedor p LEFT JOIN resena r ON r.proveedor_id = p.id AND r.oculta = 0
                 LEFT JOIN usuario uc ON uc.id = p.creado_por
            GROUP BY p.id, p.nombre, p.categoria, p.zona
            ORDER BY COUNT(r.id) = 0, AVG(r.estrellas * 1.0) DESC, COUNT(r.id) DESC, p.nombre"""
        with self._engine.connect() as con:
            filas = [dict(f) for f in con.execute(text(sql), {"demo": PATRON_CORREO_DEMO}).mappings()]
        return [f for f in filas if con_ejemplo or not f["ejemplo"]]

    def metricas(self, con_ejemplo: bool = False) -> dict[str, Any]:
        # Los datos de demostración (cuentas @demo.plazadata.test) no cuentan en los informes.
        demo = "(SELECT id FROM usuario WHERE correo LIKE :d)"
        p = {"d": "-" if con_ejemplo else PATRON_CORREO_DEMO}     # con datos de ejemplo, el filtro no excluye a nadie
        with self._engine.connect() as con:
            proveedores = int(con.execute(text(
                f"SELECT COUNT(*) FROM proveedor WHERE creado_por IS NULL OR creado_por NOT IN {demo}"), p).scalar() or 0)
            resenas, promedio, autores = con.execute(text(
                f"SELECT COUNT(*), AVG(estrellas * 1.0), COUNT(DISTINCT usuario_id) FROM resena WHERE oculta = 0 AND usuario_id NOT IN {demo}"),
                p).fetchone()
            ocultas = int(con.execute(text(f"SELECT COUNT(*) FROM resena WHERE oculta = 1 AND usuario_id NOT IN {demo}"), p).scalar() or 0)
            pendientes = int(con.execute(text(
                f"SELECT COUNT(DISTINCT rr.resena_id) FROM reporte_resena rr JOIN resena r ON r.id = rr.resena_id WHERE r.usuario_id NOT IN {demo}"),
                p).scalar() or 0)
            fechas = [f[0] for f in con.execute(text(f"SELECT creado_en FROM resena WHERE usuario_id NOT IN {demo}"), p)]
            demo_prov = int(con.execute(text(f"SELECT COUNT(*) FROM proveedor WHERE creado_por IN {demo}"), p).scalar() or 0)
            demo_res = int(con.execute(text(f"SELECT COUNT(*) FROM resena WHERE usuario_id IN {demo}"), p).scalar() or 0)
        return {"proveedores": proveedores, "resenas": int(resenas or 0), "promedio": round(float(promedio), 2) if promedio else None,
                "restaurantes_que_opinan": int(autores or 0), "ocultas": ocultas, "con_reportes": pendientes, "fechas_resenas": fechas,
                "demo_proveedores": demo_prov, "demo_resenas": demo_res}


class ComunidadService:
    def __init__(self, repo: ComunidadRepository, reloj: Callable[[], datetime],
                 nombre_restaurante: Callable[[int], Optional[str]]) -> None:
        self._repo = repo
        self._reloj = reloj
        self._nombre_restaurante = nombre_restaurante

    @staticmethod
    def _salida(f: dict[str, Any]) -> ProveedorOut:
        return ProveedorOut(id=f["id"], nombre=f["nombre"], categoria=f["categoria"],
                            categoria_etiqueta=CATEGORIAS_PROVEEDOR.get(f["categoria"], "Otros"), zona=f["zona"],
                            promedio=round(float(f["promedio"]), 1) if f["promedio"] is not None else None, resenas=int(f["n"]),
                            ejemplo=bool(f.get("ejemplo")))

    def _exigir_nombre(self, usuario_id: int) -> None:
        if not self._nombre_restaurante(usuario_id):
            raise FaltaNombreRestaurante("Agrega el nombre de tu restaurante en Cuenta: así sabrán quién opina.")

    def listar(self, q: str, categoria: Optional[str], orden: str, limite: int = 50) -> list[ProveedorOut]:
        if categoria and categoria not in CATEGORIAS_PROVEEDOR:
            raise ErrorDominio("Categoría no válida")
        if orden not in ORDENES:
            raise ErrorDominio("Orden no válido")
        return [self._salida(f) for f in self._repo.listar(q.strip(), categoria, orden, limite)]

    def detalle(self, proveedor_id: int, usuario_id: Optional[int]) -> ProveedorDetalle:
        f = self._repo.proveedor(proveedor_id)
        if not f:
            raise ProveedorNoExiste("El proveedor no existe.")
        dist = self._repo.distribucion(proveedor_id)
        resenas = [ResenaOut(
            id=r["id"], autor=r["autor"] or "Restaurante", estrellas=int(r["estrellas"]), comentario=r["comentario"],
            fecha=str(r["actualizado_en"])[:10], editada=str(r["actualizado_en"])[:16] != str(r["creado_en"])[:16],
            es_mia=usuario_id is not None and r["usuario_id"] == usuario_id, reportada_por_mi=bool(r["reportada"]),
            oculta=bool(r["oculta"]),
        ) for r in self._repo.resenas(proveedor_id, usuario_id)]
        return ProveedorDetalle(proveedor=self._salida(f), distribucion={str(e): dist.get(e, 0) for e in range(5, 0, -1)},
                                resenas=resenas, aviso=AVISO)

    def crear_proveedor(self, datos: ProveedorIn, usuario_id: int) -> ProveedorOut:
        self._exigir_nombre(usuario_id)
        if datos.categoria not in CATEGORIAS_PROVEEDOR:
            raise ErrorDominio("Categoría no válida")
        clave = nombre_clave(datos.nombre)
        if len(clave) < 2:
            raise ErrorDominio("Escribe el nombre del proveedor")
        nuevo = self._repo.crear(datos.nombre, clave, datos.categoria, datos.zona, usuario_id, self._reloj())
        if nuevo is None:
            raise ProveedorDuplicado(self._repo.id_por_clave(clave) or 0)
        return self._salida(self._repo.proveedor(nuevo))

    def guardar_resena(self, proveedor_id: int, usuario_id: int, datos: ResenaIn) -> ProveedorDetalle:
        self._exigir_nombre(usuario_id)
        if not self._repo.proveedor(proveedor_id):
            raise ProveedorNoExiste("El proveedor no existe.")
        self._repo.guardar_resena(proveedor_id, usuario_id, datos.estrellas, datos.comentario, self._reloj())
        return self.detalle(proveedor_id, usuario_id)

    def borrar_resena(self, proveedor_id: int, usuario_id: int) -> bool:
        return self._repo.borrar_resena(proveedor_id, usuario_id)

    def reportar(self, resena_id: int, usuario_id: int, motivo: str) -> None:
        if motivo not in MOTIVOS_REPORTE:
            raise ErrorDominio("Motivo no válido")
        autor = self._repo.autor_de_resena(resena_id)
        if autor is None:
            raise ProveedorNoExiste("La opinión no existe.")
        if autor == usuario_id:
            raise ReporteNoPermitido("No puedes reportar tu propia opinión.")
        self._repo.reportar(resena_id, usuario_id, motivo, self._reloj(), REPORTES_PARA_OCULTAR)

"""Carga o borra DATOS DE EJEMPLO para presentar la comunidad de proveedores en vivo.

Los nombres y comentarios son realistas pero inventados (no corresponden a negocios reales), y quedan identificados:
- La app muestra la franja «Datos de ejemplo para la presentación» en Proveedores y en cada proveedor de ejemplo.
- Las cuentas usan correos @demo.plazadata.test (dominio reservado: no se puede registrar desde la app).
- Lo que publican estas cuentas no cuenta en los informes de /admin.

Uso:
    python cargar_demo.py            carga (o vuelve a cargar) los datos de ejemplo y muestra la contraseña de las cuentas
    python cargar_demo.py --borrar   borra todos los datos de ejemplo

Lee DATABASE_URL del entorno (igual que actualizar_sipsa.py). Para Render: cargar_demo_render.bat.
"""
from __future__ import annotations

import argparse
import secrets
import sys
from datetime import timedelta

from argon2 import PasswordHasher
from sqlalchemy import text
from sqlalchemy.engine import Engine

from plazadata.comunidad import ComunidadRepository
from plazadata.config import Settings
from plazadata.cuentas import CuentasService
from plazadata.db import crear_motor, inicializar_esquema
from plazadata.domain import DOMINIO_DEMO, PATRON_CORREO_DEMO, REPORTES_PARA_OCULTAR, nombre_clave
from plazadata.repositories import CuentasRepository
from plazadata.schemas import AlertaPref, Preferencias
from plazadata.services import ahora_utc

RESTAURANTES = [
    ("demo1", "Restaurante La Sazón de Laureles"),
    ("demo2", "Asadero El Fogón Paisa"),
    ("demo3", "Cafetería Buen Día"),
    ("demo4", "Restaurante Sabor de Casa"),
]
PROVEEDORES = [
    ("Frutas y Verduras La Cosecha", "frutas_verduras", "Central Mayorista"),
    ("Distribuidora El Surtidor", "frutas_verduras", "Plaza Minorista"),
    ("Papas Don Ramiro", "tuberculos", "Central Mayorista"),
    ("Carnes La Res de Oro", "carnes", "Bello"),
    ("Avícola El Galpón", "pollo_huevos", "Itagüí"),
    ("Pescadería Mar Azul", "pescado", "Plaza Minorista"),
    ("Lácteos Pradera Verde", "lacteos", "Envigado"),
    ("Abarrotes El Granero", "granos_abarrotes", "Medellín, centro"),
]
# (proveedor, restaurante, estrellas, comentario, hace_dias)
OPINIONES = [
    (0, 0, 5, "Siempre llega temprano y la verdura viene fresca. Precios cerca de los de la Central.", 20),
    (0, 1, 4, "Buena calidad. A veces el tomate llega muy maduro, pero lo cambian sin problema.", 12),
    (0, 2, 5, "Cumplido y con buen precio en frutas para jugos.", 5),
    (1, 0, 3, "Precios más altos que la Central Mayorista; sirve cuando falta algo a última hora.", 16),
    (1, 3, 2, "Dos veces llegó tarde y el pedido incompleto.", 9),
    (2, 1, 5, "La papa capira viene bien seleccionada y el precio es justo.", 18),
    (2, 3, 4, "Buen producto. Pedir con un día de anticipación.", 7),
    (3, 0, 4, "Carne de buena calidad; la sobrebarriga a buen precio.", 14),
    (3, 2, 3, "Cumple, pero los precios suben sin avisar.", 6),
    (4, 1, 5, "Pollo fresco y entrega puntual todos los días.", 11),
    (4, 2, 4, "Huevo de buen tamaño. Recomendado.", 4),
    (5, 3, 4, "Tilapia fresca. Conviene ir temprano.", 10),
    (6, 0, 4, "Buen queso campesino y entrega a domicilio en Envigado.", 8),
    (7, 1, 5, "Arroz y fríjol con buen precio por bulto.", 13),
    (7, 2, 4, "Buen surtido de granos. Aceptan pago por transferencia.", 3),
]
# Una opinión ofensiva que reportan los otros tres restaurantes: queda oculta y sirve para mostrar la moderación en /admin.
OPINION_MODERADA = (1, 3, 1, "Pésimos, no les compren nunca. Son unos ladrones.", 2)
CANASTA_DEMO = ["Papa capira", "Tomate chonto regional", "Cebolla cabezona blanca", "Aguacate Hass",
                "Limón Tahití", "Arroz de primera", "Pechuga de pollo"]


def correo(usuario: str) -> str:
    return f"{usuario}@{DOMINIO_DEMO}"


def ids_demo(engine: Engine) -> list[int]:
    with engine.connect() as con:
        return [int(f[0]) for f in con.execute(text("SELECT id FROM usuario WHERE correo LIKE :d"), {"d": PATRON_CORREO_DEMO})]


def borrar(engine: Engine) -> tuple[int, int]:
    usuarios = ids_demo(engine)
    if not usuarios:
        return 0, 0
    marcadores = ", ".join(str(i) for i in usuarios)          # enteros leídos de la base: no hay entrada externa
    with engine.begin() as con:
        provs = [int(f[0]) for f in con.execute(text(f"SELECT id FROM proveedor WHERE creado_por IN ({marcadores})"))]  # nosec B608
        for p in provs:                                       # también las opiniones reales que hubiera en un proveedor demo
            con.execute(text("DELETE FROM reporte_resena WHERE resena_id IN (SELECT id FROM resena WHERE proveedor_id = :p)"), {"p": p})
            con.execute(text("DELETE FROM resena WHERE proveedor_id = :p"), {"p": p})
            con.execute(text("DELETE FROM proveedor WHERE id = :p"), {"p": p})
    repo = CuentasRepository(engine)
    for u in usuarios:
        repo.eliminar_usuario(u)
    return len(usuarios), len(provs)


def cargar(engine: Engine, clave: str) -> dict[str, int]:
    borrar(engine)                                            # cada carga parte de cero (también limpia versiones anteriores)
    ahora = ahora_utc()
    ph = PasswordHasher()
    repo_c = CuentasRepository(engine)
    cuentas = CuentasService(repo_c, reloj=ahora_utc, hasher=ph)
    comunidad = ComunidadRepository(engine)

    usuarios: list[int] = []
    for usuario, nombre in RESTAURANTES:
        existente = repo_c.usuario_por_correo(correo(usuario))
        if existente:
            uid = int(existente["id"])
            with engine.begin() as con:                       # nueva contraseña en cada carga
                con.execute(text("UPDATE usuario SET hash_clave = :h, nombre_restaurante = :n WHERE id = :i"),
                            {"h": ph.hash(clave), "n": nombre, "i": uid})
        else:
            uid = repo_c.crear_usuario(correo(usuario), nombre, ph.hash(clave), ahora - timedelta(days=25))
        usuarios.append(int(uid))

    proveedores: list[int] = []
    for k, (nombre, categoria, zona) in enumerate(PROVEEDORES):
        clave_p = nombre_clave(nombre)
        pid = comunidad.id_por_clave(clave_p) or comunidad.crear(nombre, clave_p, categoria, zona, usuarios[k % len(usuarios)],
                                                                   ahora - timedelta(days=24 - k))
        proveedores.append(int(pid))

    for p, r, estrellas, comentario, dias in OPINIONES + [OPINION_MODERADA]:
        comunidad.guardar_resena(proveedores[p], usuarios[r], estrellas, comentario, ahora - timedelta(days=dias))

    p, r = OPINION_MODERADA[0], OPINION_MODERADA[1]
    with engine.connect() as con:
        rid = int(con.execute(text("SELECT id FROM resena WHERE proveedor_id = :p AND usuario_id = :u"),
                              {"p": proveedores[p], "u": usuarios[r]}).scalar())
    for otro in [u for i, u in enumerate(usuarios) if i != r][:REPORTES_PARA_OCULTAR]:
        comunidad.reportar(rid, otro, "ofensivo", ahora, REPORTES_PARA_OCULTAR)

    cuentas.guardar_preferencias(usuarios[0], Preferencias(
        mercado="mayorista", canasta=CANASTA_DEMO,
        alertas={"Papa capira": AlertaPref(umbral=5, activa=True), "Tomate chonto regional": AlertaPref(umbral=5, activa=True)}))
    return {"restaurantes": len(usuarios), "proveedores": len(proveedores), "opiniones": len(OPINIONES) + 1}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Datos de ejemplo de PlazaData")
    ap.add_argument("--borrar", action="store_true", help="borra todos los datos de ejemplo")
    args = ap.parse_args(argv)
    settings = Settings.from_env()
    engine = crear_motor(settings.database_url)
    inicializar_esquema(engine)
    if args.borrar:
        n_u, n_p = borrar(engine)
        print(f"Datos de ejemplo borrados: {n_u} cuentas y {n_p} proveedores.")
        return 0
    clave = secrets.token_urlsafe(9)                         # nueva en cada carga; no se guarda en ningún archivo
    r = cargar(engine, clave)
    print(f"Datos de ejemplo cargados: {r['restaurantes']} restaurantes, {r['proveedores']} proveedores y {r['opiniones']} opiniones.")
    print("Cuentas (todas con la misma contraseña):")
    for usuario, nombre in RESTAURANTES:
        print(f"  {correo(usuario):30} {nombre}")
    print(f"Contraseña: {clave}")
    print("La cuenta demo1 ya tiene canasta y alertas. Para borrar todo: python cargar_demo.py --borrar")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

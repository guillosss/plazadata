"""Carga o borra DATOS DE EJEMPLO para presentar la comunidad de proveedores en vivo.

Los nombres y comentarios son realistas pero inventados (no corresponden a negocios reales), y quedan identificados:
- La app muestra la franja «Datos de ejemplo para la presentación» en Proveedores y en cada proveedor de ejemplo.
- Las cuentas usan correos @demo.plazadata.test (dominio reservado: no se puede registrar desde la app).
- Lo que publican estas cuentas no cuenta en los informes de /admin.

Crea 12 restaurantes, 20 proveedores y cerca de 100 opiniones con nombres inventados.

Uso:
    python cargar_demo.py            carga (o vuelve a cargar) los datos de ejemplo y muestra la contraseña de las cuentas
    python cargar_demo.py --borrar   borra todos los datos de ejemplo

Lee DATABASE_URL del entorno (igual que actualizar_sipsa.py). Para Render: cargar_demo_render.bat.
"""
from __future__ import annotations

import argparse
import random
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
    ("demo5", "Corrientazo Doña Marta"),
    ("demo6", "Restaurante El Rincón de Envigado"),
    ("demo7", "Parrilla Los Compadres"),
    ("demo8", "Comidas Rápidas La Esquina"),
    ("demo9", "Restaurante Mi Tierra Bello"),
    ("demo10", "Cocina Criolla Las Palmas"),
    ("demo11", "Restaurante Vegetariano Semilla"),
    ("demo12", "Fonda El Arriero de Itagüí"),
]
# (nombre, categoría, zona, calidad de 1 a 5: inclina las calificaciones de ese proveedor)
PROVEEDORES = [
    ("Frutas y Verduras La Cosecha", "frutas_verduras", "Central Mayorista", 5),
    ("Distribuidora El Surtidor", "frutas_verduras", "Plaza Minorista", 3),
    ("Hortalizas Don Efraín", "frutas_verduras", "Central Mayorista", 4),
    ("Fruver La Huerta del Valle", "frutas_verduras", "Envigado", 4),
    ("Papas Don Ramiro", "tuberculos", "Central Mayorista", 5),
    ("Plátanos y Yucas El Paisa", "tuberculos", "Plaza Minorista", 4),
    ("Carnes La Res de Oro", "carnes", "Bello", 4),
    ("Carnicería San Joaquín", "carnes", "Laureles", 3),
    ("Porcinos El Cerdito Feliz", "carnes", "Itagüí", 4),
    ("Avícola El Galpón", "pollo_huevos", "Itagüí", 5),
    ("Huevos Granja Santa Elena", "pollo_huevos", "Santa Elena", 4),
    ("Pollos La Pradera", "pollo_huevos", "Bello", 3),
    ("Pescadería Mar Azul", "pescado", "Plaza Minorista", 4),
    ("Mariscos del Pacífico", "pescado", "Central Mayorista", 3),
    ("Lácteos Pradera Verde", "lacteos", "Envigado", 4),
    ("Quesos y Lácteos El Ordeño", "lacteos", "Rionegro", 5),
    ("Abarrotes El Granero", "granos_abarrotes", "Medellín, centro", 5),
    ("Distribuidora de Granos La Bodega", "granos_abarrotes", "Central Mayorista", 4),
    ("Aceites y Abarrotes Don Pacho", "granos_abarrotes", "Itagüí", 3),
    ("Desechables y Empaques La 33", "otros", "Medellín, centro", 4),
]
COMENTARIOS = {
    "frutas_verduras": {
        5: ["La verdura llega fresca y bien seleccionada; precios cerca de los de la Central.", "Siempre cumplen temprano, antes de abrir la cocina. Muy recomendados.", "Buen precio en fruta para jugos y nunca nos han quedado mal."],
        4: ["Buena calidad. A veces el tomate llega muy maduro, pero lo cambian sin problema.", "Precios justos y buen trato. Hay que pedir con un día de anticipación.", "La cebolla y la papa salen más baratas que en la tienda del barrio."],
        3: ["Cumplen, pero los precios suben sin avisar. Toca comparar.", "La calidad varía según la semana; unas veces muy bien, otras no tanto."],
        2: ["Dos veces llegó tarde y el pedido incompleto.", "Más caros que la Central; sirve solo para emergencias."],
    },
    "tuberculos": {
        5: ["La papa capira viene bien seleccionada y el precio es justo.", "Plátano verde de buen tamaño, siempre parejo."],
        4: ["Buen producto. Conviene pedir el bulto completo para que salga mejor.", "Cumplidos con la entrega; la yuca a veces viene con mucha tierra."],
        3: ["El precio está bien, pero la papa a veces viene revuelta de tamaños.", "Entregan bien, aunque no siempre a la hora acordada."],
        2: ["Me llegó papa dañada en el fondo del bulto y no la quisieron cambiar."],
    },
    "carnes": {
        5: ["Carne de muy buena calidad y cortes bien hechos.", "La sobrebarriga y la costilla a buen precio, siempre frescas."],
        4: ["Buena carne. Los precios subieron este mes, pero siguen siendo competitivos.", "Cumplen con el pedido y la cadena de frío; recomendados."],
        3: ["La calidad es buena, pero los precios suben sin avisar.", "Bien en general, aunque a veces la carne viene con mucha grasa."],
        2: ["El peso no siempre coincide con lo facturado. Hay que pesar al recibir."],
    },
    "pollo_huevos": {
        5: ["Pollo fresco y entrega puntual todos los días.", "Huevo de buen tamaño y casi nunca llegan rotos."],
        4: ["Buen pollo; a veces la pechuga viene más pequeña de lo normal.", "Precios estables y buen trato. Recomendados."],
        3: ["Cumplen, pero hay semanas en que el precio del huevo se dispara.", "El pollo es bueno, pero la entrega a veces se retrasa."],
        2: ["Llegaron varios huevos rotos y el reclamo tardó una semana."],
    },
    "pescado": {
        5: ["Tilapia fresca y bien limpia. Conviene ir temprano."],
        4: ["Buen pescado; el precio de los mariscos sube mucho en temporada.", "Producto fresco y buena atención."],
        3: ["Bien en calidad, pero caros comparados con la Plaza.", "A veces no tienen lo que se pidió y toca cambiar el menú."],
        2: ["El camarón llegó descongelado. No volvimos a pedir."],
    },
    "lacteos": {
        5: ["Queso campesino excelente y entrega a domicilio.", "La mejor cuajada que hemos conseguido, y a buen precio."],
        4: ["Buen queso; a veces llega muy salado, pero en general bien.", "Cumplidos y con buenos precios por cantidad."],
        3: ["La leche llega bien, pero el queso no siempre es el mismo.", "Precios algo altos, aunque la calidad compensa."],
        2: ["Dos veces el queso llegó con mal olor."],
    },
    "granos_abarrotes": {
        5: ["Arroz y fríjol con buen precio por bulto.", "Buen surtido y aceptan pago por transferencia. Muy cumplidos."],
        4: ["Buenos precios en granos; la entrega es los martes y viernes.", "Atienden bien y tienen casi todo lo que se necesita."],
        3: ["Los precios están bien, pero a veces no tienen la marca que se pidió.", "Cumplen, aunque hay que insistir para que despachen a tiempo."],
        2: ["El aceite subió dos veces el mismo mes sin avisar."],
    },
    "otros": {
        5: ["Desechables a buen precio y despachan el mismo día."],
        4: ["Buen surtido de empaques para domicilios.", "Precios justos; la entrega puede tardar un día."],
        3: ["Bien, pero los precios cambian mucho de una semana a otra."],
        2: ["Las bolsas llegaron de un calibre más delgado del que pedimos."],
    },
}
# Una opinión ofensiva que reportan otros tres restaurantes: queda oculta y sirve para mostrar la moderación en /admin.
OPINION_MODERADA = (1, 3, 1, "Pésimos, no les compren nunca. Son unos ladrones.", 2)


def generar_opiniones(semilla: int = 2026) -> list[tuple[int, int, int, str, int]]:
    """Opiniones variadas y reproducibles: (proveedor, restaurante, estrellas, comentario, hace_días)."""
    rnd = random.Random(semilla)  # nosec B311
    salida = []
    for p, (_, categoria, _, calidad) in enumerate(PROVEEDORES):
        autores = rnd.sample(range(len(RESTAURANTES)), rnd.randint(3, 7))
        usados: set[str] = set()                       # un mismo comentario no se repite en un proveedor
        for r in autores:
            if (p, r) == OPINION_MODERADA[:2]:
                continue
            estrellas = max(2, min(5, calidad + rnd.choice([-1, 0, 0, 0, 1]) - (1 if rnd.random() < 0.08 else 0)))
            libres = [t for t in COMENTARIOS[categoria][estrellas] if t not in usados]
            comentario = rnd.choice(libres) if libres and rnd.random() < 0.85 else None    # algunos solo califican
            if comentario:
                usados.add(comentario)
            salida.append((p, r, estrellas, comentario, rnd.randint(1, 60)))
    return salida


OPINIONES = generar_opiniones()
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
    for k, (nombre, categoria, zona, _calidad) in enumerate(PROVEEDORES):
        clave_p = nombre_clave(nombre)
        pid = comunidad.id_por_clave(clave_p) or comunidad.crear(nombre, clave_p, categoria, zona, usuarios[k % len(usuarios)],
                                                                   ahora - timedelta(days=70 - 2 * k))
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

"""Carga o borra DATOS DE EJEMPLO para presentar la comunidad de proveedores en vivo.

Los nombres y comentarios son realistas pero inventados (no corresponden a negocios reales), y quedan identificados:
- La app muestra la franja «Datos de ejemplo para la presentación» en Proveedores y en cada proveedor de ejemplo.
- Las cuentas usan correos @demo.plazadata.test (dominio reservado: no se puede registrar desde la app).
- Lo que publican estas cuentas no cuenta en los informes de /admin.
- El uso simulado (unos 60 navegadores durante 8 semanas) usa identificadores «ejemplo-…»: /admin solo lo muestra
  si se activa «Incluir datos de ejemplo», y entonces avisa con una franja que son datos simulados.

Crea 12 restaurantes, 20 proveedores, cerca de 100 opiniones, canastas y alertas para cada cuenta y el uso simulado.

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
from datetime import datetime, timedelta
from typing import Optional

from argon2 import PasswordHasher
from sqlalchemy import text
from sqlalchemy.engine import Engine

from plazadata.comunidad import ComunidadRepository
from plazadata.config import Settings
from plazadata.cuentas import CuentasService
from plazadata.db import crear_motor, inicializar_esquema
from plazadata.domain import DOMINIO_DEMO, PATRON_CORREO_DEMO, PREFIJO_CLIENTE_EJEMPLO, REPORTES_PARA_OCULTAR, nombre_clave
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

#: Productos frecuentes del SIPSA en Medellín. Se usan los que existan en la base; si no hay precios cargados, se usan tal cual.
PRODUCTOS_SIMULADOS = [
    "Papa capira", "Tomate chonto regional", "Cebolla cabezona blanca", "Aguacate Hass", "Limón Tahití", "Plátano hartón verde",
    "Zanahoria", "Arroz de primera", "Frijol cargamanto rojo", "Pechuga de pollo", "Huevo rojo AA", "Carne de res, bola",
    "Cebolla junca", "Yuca", "Banano criollo", "Mora de Castilla", "Tomate de árbol", "Lulo", "Pimentón", "Repollo blanco",
    "Queso campesino", "Leche en polvo", "Cilantro", "Mango Tommy", "Lomo de cerdo", "Tilapia roja entera congelada",
]
#: Peso relativo de cada producto en el interés simulado (los primeros, más consultados).
PESOS_PRODUCTOS = [14, 12, 10, 9, 8, 8, 6, 7, 5, 7, 6, 5, 4, 4, 3, 3, 3, 3, 3, 2, 3, 2, 2, 2, 2, 1]
CRITERIOS_TOP = ["economicos"] * 5 + ["bajaron"] * 3 + ["subieron"] * 2
CATEGORIAS_TOP = ["", "", "verduras", "frutas", "tuberculos", "carnes", "pollo_huevos", "granos", "verduras", "frutas"]
NAVEGADORES_SIMULADOS = 60
SEMANAS_SIMULADAS = 8


def correo(usuario: str) -> str:
    return f"{usuario}@{DOMINIO_DEMO}"


def ids_demo(engine: Engine) -> list[int]:
    with engine.connect() as con:
        return [int(f[0]) for f in con.execute(text("SELECT id FROM usuario WHERE correo LIKE :d"), {"d": PATRON_CORREO_DEMO})]


def borrar_uso_simulado(engine: Engine) -> int:
    with engine.begin() as con:
        return con.execute(text("DELETE FROM evento_uso WHERE cliente LIKE :e"), {"e": PREFIJO_CLIENTE_EJEMPLO + "%"}).rowcount or 0


def productos_disponibles(engine: Engine) -> list[str]:
    with engine.connect() as con:
        existentes = {f[0] for f in con.execute(text("SELECT nombre FROM producto"))}
    elegidos = [p for p in PRODUCTOS_SIMULADOS if p in existentes]
    return elegidos if len(elegidos) >= 8 else PRODUCTOS_SIMULADOS


def generar_uso(productos: list[str], ahora: datetime, semilla: int = 2026) -> list[tuple[str, str, Optional[str], datetime]]:
    """Uso anónimo simulado: navegadores que llegan durante 8 semanas, con un embudo y una retención plausibles."""
    rnd = random.Random(semilla)
    pesos = PESOS_PRODUCTOS[:len(productos)]
    eventos: list[tuple[str, str, Optional[str], datetime]] = []
    inicio = ahora - timedelta(weeks=SEMANAS_SIMULADAS)
    for i in range(NAVEGADORES_SIMULADOS):
        cliente = f"{PREFIJO_CLIENTE_EJEMPLO}{i:03d}-{rnd.randrange(16**6):06x}"
        llegada = inicio + timedelta(days=(i * SEMANAS_SIMULADAS * 7) / NAVEGADORES_SIMULADOS + rnd.random())
        fiel = rnd.random()                                   # qué tan seguido vuelve
        cuenta, comunidad = rnd.random() < 0.22, rnd.random() < 0.2
        alerta = rnd.random() < 0.35
        dia, primera = llegada, True
        while dia < ahora:
            # más uso sábado y domingo (día de mercado) y entre las 6 y las 9 de la mañana o al mediodía
            hora = rnd.choice([6, 7, 7, 8, 8, 9, 11, 12, 12, 13, 19, 20])
            t = dia.replace(hour=(hora + 5) % 24, minute=rnd.randrange(60))          # hora de Colombia → UTC
            eventos.append((cliente, "abrir_app", None, t))
            if primera:
                canasta = rnd.choices(productos, weights=pesos, k=rnd.randint(4, 9))
                eventos.append((cliente, "completar_canasta", str(len(set(canasta))), t + timedelta(minutes=1)))
                for prod in set(canasta):
                    eventos.append((cliente, "agregar_insumo", prod, t + timedelta(minutes=1)))
            for _ in range(rnd.randint(0, 3)):
                eventos.append((cliente, "ver_historico", rnd.choices(productos, weights=pesos)[0], t + timedelta(minutes=2)))
            if rnd.random() < 0.45:
                crit = rnd.choice(CRITERIOS_TOP)
                cat = rnd.choice(CATEGORIAS_TOP)
                eventos.append((cliente, "ver_top", crit + (":" + cat if cat else ""), t + timedelta(minutes=3)))
            if rnd.random() < 0.3:
                eventos.append((cliente, "ver_proveedores", None, t + timedelta(minutes=4)))
                eventos.append((cliente, "ver_proveedor", None, t + timedelta(minutes=5)))
            if primera and alerta:
                eventos.append((cliente, "crear_alerta", rnd.choices(productos, weights=pesos)[0], t + timedelta(minutes=6)))
                eventos.append((cliente, "guardar_alertas", None, t + timedelta(minutes=6)))
            if primera and cuenta:
                eventos.append((cliente, "crear_cuenta", None, t + timedelta(minutes=7)))
            if comunidad and not primera and rnd.random() < 0.6:
                eventos.append((cliente, "publicar_resena", str(rnd.randint(3, 5)), t + timedelta(minutes=8)))
            primera = False
            if rnd.random() > 0.35 + 0.6 * fiel:              # abandona
                break
            dia = dia + timedelta(days=rnd.choice([2, 3, 4, 6, 7, 7, 8, 13]))
            if rnd.random() < 0.45:                           # muchos vuelven el fin de semana, cuando hacen mercado
                dia = dia + timedelta(days=(5 - dia.weekday()) % 7 + rnd.choice([0, 1]))
    return [e for e in eventos if e[3] < ahora]


def borrar(engine: Engine) -> tuple[int, int]:
    borrar_uso_simulado(engine)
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

    # canastas y alertas de las demás cuentas (alimentan «Demanda de productos» en /admin)
    productos = productos_disponibles(engine)
    rnd = random.Random(7)
    pesos = PESOS_PRODUCTOS[:len(productos)]
    for uid in usuarios[1:]:
        canasta = list(dict.fromkeys(rnd.choices(productos, weights=pesos, k=9)))[:7]
        alertas = {p: AlertaPref(umbral=rnd.choice([5, 8, 10]), activa=True) for p in rnd.sample(canasta, k=rnd.randint(1, 3))}
        cuentas.guardar_preferencias(uid, Preferencias(mercado=rnd.choice(["mayorista", "mayorista", "minorista"]),
                                                       canasta=canasta, alertas=alertas))

    uso = generar_uso(productos, ahora)
    with engine.begin() as con:
        con.execute(text("INSERT INTO evento_uso (cliente, evento, detalle, creado_en) VALUES (:c, :e, :d, :t)"),
                    [{"c": c, "e": e, "d": d, "t": t} for c, e, d, t in uso])
    return {"restaurantes": len(usuarios), "proveedores": len(proveedores), "opiniones": len(OPINIONES) + 1,
            "eventos": len(uso), "navegadores": len({c for c, *_ in uso})}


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
    print(f"Datos de ejemplo cargados: {r['restaurantes']} restaurantes, {r['proveedores']} proveedores, {r['opiniones']} opiniones "
          f"y {r['eventos']} eventos de uso simulado de {r['navegadores']} navegadores.")
    print("Cuentas (todas con la misma contraseña):")
    for usuario, nombre in RESTAURANTES:
        print(f"  {correo(usuario):30} {nombre}")
    print(f"Contraseña: {clave}")
    print("Todas las cuentas tienen canasta y alertas. En /admin activa «Incluir datos de ejemplo» para ver el uso simulado.")
    print("Para borrar todo: python cargar_demo.py --borrar")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

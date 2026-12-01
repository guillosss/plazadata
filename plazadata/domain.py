"""Reglas del dominio, sin dependencias de web ni de base de datos (fáciles de probar)."""
from __future__ import annotations

from dataclasses import dataclass


class ErrorDominio(Exception):
    """Error esperable causado por una entrada inválida; se traduce a una respuesta 4xx."""


class MercadoInvalido(ErrorDominio):
    pass


class EventoNoPermitido(ErrorDominio):
    pass


@dataclass(frozen=True)
class Mercado:
    clave: str
    etiqueta: str
    #: Patrón LIKE del nombre con que el DANE identifica la fuente (constante, no viene del usuario).
    patron: str


MERCADOS: dict[str, Mercado] = {
    "mayorista": Mercado("mayorista", "Central Mayorista", "%Central Mayorista%"),
    "minorista": Mercado("minorista", "Plaza Minorista", "%Plaza Minorista%"),
}

CANASTA_DEFECTO: tuple[str, ...] = ("Papa capira", "Tomate chonto regional", "Cebolla cabezona blanca", "Aguacate Hass")
MAX_PRODUCTOS_POR_CONSULTA: int = 40

#: Lista cerrada de eventos de uso: la API rechaza cualquier otro valor.
EVENTOS: frozenset[str] = frozenset({
    "abrir_app", "completar_canasta", "agregar_insumo", "quitar_insumo", "cambiar_mercado", "ver_historico",
    "crear_alerta", "guardar_alertas", "abrir_comentario", "enviar_comentario", "instalar_app",
    "crear_cuenta", "iniciar_sesion", "cerrar_sesion", "pedir_recuperacion", "restablecer_clave",
    "ver_top", "ver_proveedores", "ver_proveedor", "crear_proveedor", "publicar_resena", "reportar_resena",
})


# ---------------------------------------------------------------- comunidad de proveedores
#: Lista cerrada de categorías de proveedor.
#: Cuentas de demostración (cargar_demo.py). Su dominio está reservado (.test), no se puede registrar desde la app
#: y lo que publican no cuenta en los informes de /admin.
DOMINIO_DEMO = "demo.plazadata.test"
PATRON_CORREO_DEMO = "%@" + DOMINIO_DEMO
#: Uso simulado de ejemplo (cargar_demo.py): identificadores anónimos con este prefijo. Fuera del informe salvo que se pida.
PREFIJO_CLIENTE_EJEMPLO = "ejemplo-"

CATEGORIAS_PROVEEDOR: dict[str, str] = {
    "frutas_verduras": "Frutas y verduras",
    "tuberculos": "Papa, yuca y plátano",
    "carnes": "Carnes",
    "pollo_huevos": "Pollo y huevos",
    "pescado": "Pescado y mariscos",
    "lacteos": "Lácteos",
    "granos_abarrotes": "Granos y abarrotes",
    "otros": "Otros",
}
MOTIVOS_REPORTE: dict[str, str] = {
    "ofensivo": "Lenguaje ofensivo",
    "falso": "Información falsa o engañosa",
    "datos_personales": "Publica datos personales",
    "spam": "Publicidad o spam",
    "otro": "Otro motivo",
}
#: Con este número de reportes de restaurantes distintos, la opinión se oculta hasta que el administrador la revise.
REPORTES_PARA_OCULTAR: int = 3


def nombre_clave(nombre: str) -> str:
    """Forma normalizada del nombre de un proveedor, para no crear el mismo dos veces.

    «Distribuidora  Doña Rosa S.A.S.» y «distribuidora dona rosa sas» dan la misma clave.
    """
    import unicodedata
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", nombre.lower()) if unicodedata.category(c) != "Mn")
    sin_puntos = sin_tildes.replace(".", "")            # «S.A.S.» = «SAS»
    solo = "".join(c if c.isalnum() else " " for c in sin_puntos)
    return " ".join(solo.split())


def obtener_mercado(clave: str) -> Mercado:
    try:
        return MERCADOS[clave]
    except KeyError:
        raise MercadoInvalido(f"Mercado no válido. Opciones: {', '.join(MERCADOS)}") from None


@dataclass(frozen=True)
class Unidad:
    codigo: str
    etiqueta: str


def unidad_de(nombre: str) -> Unidad:
    """Unidad en la que el DANE expresa el precio de un producto.

    - Por defecto, el boletín semanal publica «pesos por kilogramo».
    - Litro: el tablero del DANE aclara que aceites y vinagre se miden por litro.
    - Unidad: los huevos valen ~500 pesos, magnitud que solo cuadra por unidad (inferido; confirmar con el DANE).
    - Sin confirmar: «Jugo instantáneo (sobre)» no encaja ni por kilo ni por litro.
    """
    n = nombre.strip().lower()
    if n.startswith(("aceite", "vinagre")):
        return Unidad("litro", "COP/litro")
    if n.startswith("huevo"):
        return Unidad("unidad", "COP/unidad")
    if n.startswith("jugo"):
        return Unidad("sin_confirmar", "COP (unidad por confirmar)")
    return Unidad("kg", "COP/kg")


# ---------------------------------------------------------------- categorías de alimentos (grupos del SIPSA)
CATEGORIAS_ALIMENTO: dict[str, str] = {
    "verduras": "Verduras y hortalizas",
    "frutas": "Frutas",
    "tuberculos": "Papa, yuca y plátano",
    "granos": "Granos y cereales",
    "carnes": "Carnes de res y cerdo",
    "pollo_huevos": "Pollo y huevos",
    "pescados": "Pescados y mariscos",
    "lacteos": "Lácteos",
    "despensa": "Despensa y procesados",
    "otros": "Otros",
}

# Reglas en orden: gana la primera que coincide con el INICIO del nombre (o con un fragmento, si empieza con «*»).
# Siguen los grupos con que el DANE publica el SIPSA; un producto nuevo que no encaje queda en «otros».
_REGLAS_CATEGORIA: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("despensa", ("*enlatad", "*en lata", "*doy pack", "aceite", "azúcar", "panela", "sal ", "café", "chocolate", "harina",
                  "pastas", "margarina", "galletas", "gelatina", "color", "fécula", "jugo", "vinagre", "mayonesa", "salsa")),
    ("pescados", ("bagre", "basa", "bocachico", "cachama", "calamar", "camarón", "cazuela de mariscos", "langostino", "merluza",
                  "almejas", "palmitos de mar", "pargo", "róbalo", "salmón", "sierra", "tilapia", "trucha")),
    ("pollo_huevos", ("pollo ", "* de pollo", "pechuga", "muslos", "pierna pernil", "huevo")),   # «repollo» no es pollo
    ("carnes", ("carne de",)),
    ("lacteos", ("queso", "leche")),
    ("tuberculos", ("papa ", "yuca", "arracacha", "plátano")),
    ("granos", ("arroz", "fríjol", "lenteja", "garbanzo", "arveja verde seca", "maíz amarillo", "maíz blanco", "maíz pira", "avena")),
    ("frutas", ("aguacate", "arándano", "banano", "borojó", "breva", "ciruela", "coco", "curuba", "durazno", "fresa", "granadilla",
                "guanábana", "guayaba", "gulupa", "higo", "kiwi", "limón", "lulo", "mandarina", "mango", "manzana", "maracuyá",
                "melón", "mora", "naranja", "papaya", "patilla", "pera ", "pitahaya", "piña", "tangelo", "tomate de árbol",
                "uchuva", "uva", "zapote")),
    ("verduras", ("acelga", "ahuyama", "ajo", "ají", "apio", "arveja verde en vaina", "berenjena", "brócoli", "calabacín",
                  "calabaza", "cebolla", "chócolo", "cidra", "cilantro", "coles", "coliflor", "espinaca", "habichuela", "lechuga",
                  "pepino", "perejil", "pimentón", "rábano", "remolacha", "repollo", "tomate", "zanahoria")),
)


def categoria_de(nombre: str) -> str:
    """Categoría de alimento de un producto del SIPSA (clave de ``CATEGORIAS_ALIMENTO``)."""
    n = nombre.strip().lower() + " "            # el espacio final permite reglas como «papa » sin confundir «papaya»
    for categoria, patrones in _REGLAS_CATEGORIA:
        for p in patrones:
            if (p[1:] in n) if p.startswith("*") else n.startswith(p):
                return categoria
    return "otros"


def variacion_pct(actual: float, anterior: float | None) -> float | None:
    """Variación porcentual frente al valor anterior; ``None`` si no hay base de comparación."""
    if not anterior:
        return None
    return round((actual - anterior) / anterior * 100, 1)

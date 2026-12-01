"""Acceso a la base de datos: motor, definición de tablas y creación del esquema.

Las tablas se declaran con SQLAlchemy Core, así el mismo esquema sirve para SQLite (local) y PostgreSQL (nube).
"""
from __future__ import annotations

from sqlalchemy import (Column, Date, DateTime, Float, ForeignKey, Index, Integer, MetaData, Numeric,
                        PrimaryKeyConstraint, Table, Text, UniqueConstraint, create_engine)
from sqlalchemy.engine import Engine

metadata = MetaData()

mercado = Table(
    "mercado", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("nombre", Text, nullable=False, unique=True),
)
producto = Table(
    "producto", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("nombre", Text, nullable=False, unique=True),
)
precio_semanal = Table(
    "precio_semanal", metadata,
    Column("fecha", Date, nullable=False),
    Column("producto_id", Integer, ForeignKey("producto.id"), nullable=False),
    Column("mercado_id", Integer, ForeignKey("mercado.id"), nullable=False),
    Column("precio_promedio", Numeric, nullable=False),
    Column("precio_minimo", Numeric, nullable=False),
    Column("precio_maximo", Numeric, nullable=False),
    Column("fuente", Text, nullable=False),
    Column("cargado_en", DateTime, nullable=False),
    PrimaryKeyConstraint("fecha", "producto_id", "mercado_id"),
    Index("ix_precio_producto_mercado_fecha", "producto_id", "mercado_id", "fecha"),
)
evento_uso = Table(
    "evento_uso", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("cliente", Text, nullable=False),
    Column("evento", Text, nullable=False),
    Column("detalle", Text),
    Column("creado_en", DateTime, nullable=False),
    Index("ix_evento_creado_en", "creado_en"),
)
comentario = Table(
    "comentario", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("cliente", Text, nullable=False),
    Column("pantalla", Text),
    Column("texto", Text, nullable=False),
    Column("creado_en", DateTime, nullable=False),
)


# ---------------------------------------------------------------- cuentas de usuario (multiusuario)
usuario = Table(
    "usuario", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("correo", Text, nullable=False, unique=True),          # siempre en minúsculas
    Column("nombre_restaurante", Text),
    Column("hash_clave", Text, nullable=False),                   # Argon2id; nunca la clave en texto plano
    Column("mercado", Text, nullable=False, server_default="mayorista"),
    Column("acepta_datos_en", DateTime, nullable=False),          # autorización de tratamiento de datos (Ley 1581 de 2012)
    Column("creado_en", DateTime, nullable=False),
    Column("ultimo_ingreso", DateTime),
)
sesion = Table(
    "sesion", metadata,
    # Se guarda la huella SHA-256 del token, no el token: si alguien lee la base, no puede suplantar sesiones.
    Column("huella_token", Text, primary_key=True),
    Column("usuario_id", Integer, ForeignKey("usuario.id", ondelete="CASCADE"), nullable=False),
    Column("creada_en", DateTime, nullable=False),
    Column("expira_en", DateTime, nullable=False),
    Index("ix_sesion_usuario", "usuario_id"),
)
recuperacion_clave = Table(
    "recuperacion_clave", metadata,
    # Enlaces de «olvidé mi contraseña»: de un solo uso, vencen a los 30 minutos y solo se guarda la huella SHA-256.
    Column("huella_token", Text, primary_key=True),
    Column("usuario_id", Integer, ForeignKey("usuario.id", ondelete="CASCADE"), nullable=False),
    Column("creada_en", DateTime, nullable=False),
    Column("expira_en", DateTime, nullable=False),
    Column("usada_en", DateTime),
    Index("ix_recuperacion_usuario", "usuario_id"),
)
canasta_item = Table(
    "canasta_item", metadata,
    Column("usuario_id", Integer, ForeignKey("usuario.id", ondelete="CASCADE"), nullable=False),
    Column("producto", Text, nullable=False),
    Column("orden", Integer, nullable=False),
    PrimaryKeyConstraint("usuario_id", "producto"),
)
alerta = Table(
    "alerta", metadata,
    Column("usuario_id", Integer, ForeignKey("usuario.id", ondelete="CASCADE"), nullable=False),
    Column("producto", Text, nullable=False),
    Column("umbral", Numeric, nullable=False),
    Column("activa", Integer, nullable=False),                    # 0/1: funciona igual en SQLite y PostgreSQL
    PrimaryKeyConstraint("usuario_id", "producto"),
)


# ---------------------------------------------------------------- actualización automática desde el DANE
actualizacion = Table(
    "actualizacion", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("origen", Text, nullable=False),            # "arranque", "programada" o "manual"
    Column("iniciada_en", DateTime, nullable=False),
    Column("terminada_en", DateTime),
    Column("estado", Text, nullable=False),            # "en_curso", "ok" o "error"
    Column("filas", Integer),
    Column("ultima_fecha", Date),                      # última semana disponible tras actualizar
    Column("semanas_nuevas", Integer),
    Column("mensaje", Text),                           # resumen del error (sin datos sensibles)
)

# ---------------------------------------------------------------- modelos de IA (los escribe entrenar_modelos.py)
modelo_precio = Table(
    "modelo_precio", metadata,
    Column("producto", Text, nullable=False),
    Column("mercado", Text, nullable=False),           # "mayorista" o "minorista"
    Column("fecha_dato", Date, nullable=False),        # última semana con la que se entrenó
    Column("modelo", Text),                            # ETS elegido por AICc (vacío si la historia es corta)
    Column("error_modelo", Float),                     # MAPE % del backtesting a una semana
    Column("error_ingenuo", Float),                    # MAPE % del método ingenuo en las mismas semanas
    Column("cobertura", Float),                        # % de semanas de prueba dentro del rango del 80 %
    Column("pruebas", Integer, nullable=False),
    Column("cambio_ultimo", Float),
    Column("cambio_tipico", Float),
    Column("z", Float),                                # puntuación z robusta del último cambio
    Column("inusual", Integer, nullable=False),
    Column("generado_en", DateTime, nullable=False),
    PrimaryKeyConstraint("producto", "mercado"),
)
pronostico_precio = Table(
    "pronostico_precio", metadata,
    Column("producto", Text, nullable=False),
    Column("mercado", Text, nullable=False),
    Column("horizonte", Integer, nullable=False),      # 1 = próxima semana
    Column("fecha", Date, nullable=False),
    Column("precio", Float, nullable=False),
    Column("inferior", Float, nullable=False),         # rango del 80 %
    Column("superior", Float, nullable=False),
    PrimaryKeyConstraint("producto", "mercado", "horizonte"),
)

# ---------------------------------------------------------------- comunidad de proveedores
proveedor = Table(
    "proveedor", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("nombre", Text, nullable=False),
    Column("nombre_clave", Text, nullable=False, unique=True),     # nombre normalizado: evita duplicados
    Column("categoria", Text, nullable=False),
    Column("zona", Text),                                          # plaza, barrio o municipio (opcional)
    Column("creado_por", Integer),                                 # usuario que lo agregó (queda NULL si borra su cuenta)
    Column("creado_en", DateTime, nullable=False),
)
resena = Table(
    "resena", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("proveedor_id", Integer, ForeignKey("proveedor.id"), nullable=False),
    Column("usuario_id", Integer, ForeignKey("usuario.id"), nullable=False),
    Column("estrellas", Integer, nullable=False),                  # 1 a 5
    Column("comentario", Text),
    Column("creado_en", DateTime, nullable=False),
    Column("actualizado_en", DateTime, nullable=False),
    Column("oculta", Integer, nullable=False, server_default="0"),  # 1 = oculta por moderación
    UniqueConstraint("proveedor_id", "usuario_id", name="uq_resena_restaurante"),   # una opinión por restaurante y proveedor
    Index("ix_resena_proveedor", "proveedor_id"),
)
reporte_resena = Table(
    "reporte_resena", metadata,
    Column("resena_id", Integer, ForeignKey("resena.id"), nullable=False),
    Column("usuario_id", Integer, ForeignKey("usuario.id"), nullable=False),
    Column("motivo", Text, nullable=False),
    Column("creado_en", DateTime, nullable=False),
    PrimaryKeyConstraint("resena_id", "usuario_id"),
)


def crear_motor(url: str) -> Engine:
    """Crea el motor. ``pool_pre_ping`` descarta conexiones caídas (útil con bases en la nube que cierran inactivas)."""
    return create_engine(url, pool_pre_ping=True)


def inicializar_esquema(engine: Engine) -> None:
    """Crea las tablas e índices que falten. Es seguro llamarlo en cada arranque."""
    metadata.create_all(engine)
    for tabla in metadata.tables.values():   # índices añadidos después a tablas que ya existían
        for indice in tabla.indexes:
            indice.create(engine, checkfirst=True)

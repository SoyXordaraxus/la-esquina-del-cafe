"""
Migraciones ligeras e idempotentes (Fase 0, punto 0.5).

create_all() crea las tablas que faltan, pero no agrega columnas, índices ni
triggers a tablas que ya existen. aplicar_migraciones(engine) revisa con
inspect(engine) qué le falta a una base ya existente y lo aplica, con la
versión de cada motor (MySQL 8 y SQLite). Se puede llamar cuantas veces se
quiera: cada paso revisa antes de cambiar algo.

La llaman:
  - main.py al arrancar el servidor,
  - preparar.py (iniciar.bat) después de preparar la base,
  - seed.py después de create_all (así una base nueva queda igual que una migrada).

Para agregar un cambio de esquema: escribe una función _paso_<nombre>(conn, ctx)
y agrégala a PASOS. Usa los ayudantes _columnas(), _agregar_columna(),
_existe_indice() y _existe_trigger(). Actualiza también database/estructura.sql.
"""
import logging
from dataclasses import dataclass, field
from typing import Callable, Dict, List

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine

from services.estados import LOTE_ESTADO_ANTERIOR, LOTE_VIGENTE

logger = logging.getLogger("esquina.migraciones")


@dataclass
class Contexto:
    motor: str                       # "mysql" | "sqlite"
    tablas: set
    aplicados: List[str] = field(default_factory=list)
    avisos: List[str] = field(default_factory=list)


# ---------------------------------------------------------------- ayudantes
def _columnas(conn: Connection, tabla: str) -> Dict[str, dict]:
    return {c["name"]: c for c in inspect(conn).get_columns(tabla)}


def _agregar_columna(conn: Connection, ctx: Contexto, tabla: str, columna: str, ddl: Dict[str, str]) -> bool:
    """ALTER TABLE ... ADD COLUMN si falta. ddl = {"mysql": "...", "sqlite": "..."} (solo el tipo y opciones)."""
    if tabla not in ctx.tablas or columna in _columnas(conn, tabla):
        return False
    conn.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {columna} {ddl[ctx.motor]}"))
    ctx.aplicados.append(f"{tabla}.{columna}: columna agregada")
    return True


def _existe_indice(conn: Connection, tabla: str, nombre: str) -> bool:
    insp = inspect(conn)
    nombres = {i["name"] for i in insp.get_indexes(tabla)}
    nombres |= {u["name"] for u in insp.get_unique_constraints(tabla)}
    return nombre in nombres


def _existe_trigger(conn: Connection, ctx: Contexto, nombre: str) -> bool:
    if ctx.motor == "mysql":
        fila = conn.execute(
            text("SELECT 1 FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = DATABASE() AND TRIGGER_NAME = :n"),
            {"n": nombre},
        ).first()
    else:
        fila = conn.execute(text("SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = :n"), {"n": nombre}).first()
    return fila is not None


# ---------------------------------------------------------------- pasos
def _paso_estados_lote(conn: Connection, ctx: Contexto) -> None:
    """0.1: 'Disponible' -> 'Vigente' (SRS: Vigente / Agotado / Caducado)."""
    if "lote_insumo" not in ctx.tablas:
        return
    r = conn.execute(
        text("UPDATE lote_insumo SET estado = :nuevo WHERE estado = :viejo OR estado IS NULL"),
        {"nuevo": LOTE_VIGENTE, "viejo": LOTE_ESTADO_ANTERIOR},
    )
    if r.rowcount:
        ctx.aplicados.append(f"lote_insumo.estado: {r.rowcount} lote(s) de '{LOTE_ESTADO_ANTERIOR}' a '{LOTE_VIGENTE}'")
    if ctx.motor == "mysql":
        # SQLite no permite cambiar el DEFAULT de una columna; el modelo siempre manda el estado.
        actual = conn.execute(text(
            "SELECT COLUMN_DEFAULT FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'lote_insumo' AND COLUMN_NAME = 'estado'"
        )).scalar()
        if actual != LOTE_VIGENTE:
            conn.execute(text(f"ALTER TABLE lote_insumo ALTER COLUMN estado SET DEFAULT '{LOTE_VIGENTE}'"))
            ctx.aplicados.append(f"lote_insumo.estado: DEFAULT '{LOTE_VIGENTE}'")


PASOS: List[Callable[[Connection, Contexto], None]] = [
    _paso_estados_lote,
]


# ---------------------------------------------------------------- entrada
def aplicar_migraciones(engine: Engine) -> Contexto:
    """Aplica lo que falte. Regresa el contexto con lo aplicado (lista vacía = ya estaba al día)."""
    motor = engine.dialect.name
    if motor not in ("mysql", "sqlite"):
        raise RuntimeError(f"Migraciones no soportadas para el motor {motor}.")
    ctx = Contexto(motor=motor, tablas=set(inspect(engine).get_table_names()))
    for paso in PASOS:
        with engine.begin() as conn:     # cada paso en su propia transacción
            paso(conn, ctx)
    for cambio in ctx.aplicados:
        logger.info("Migración aplicada: %s", cambio)
    for aviso in ctx.avisos:
        logger.warning(aviso)
    return ctx

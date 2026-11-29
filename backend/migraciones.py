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


def _paso_codigo_lote(conn: Connection, ctx: Contexto) -> None:
    """
    CP-FUN-04 (RF 4): lote_insumo.codigo_lote, obligatorio y único por insumo.
    Filas existentes: numero_factura (hasta 30 caracteres) o L-{id_lote} si está vacío;
    si dos lotes del mismo insumo quedarían con el mismo código, al repetido se le agrega -{id_lote}.
    MySQL: la columna queda NOT NULL. SQLite no permite agregar NOT NULL a una columna
    existente: ahí la obligatoriedad la valida el servicio (en bases nuevas create_all sí la crea NOT NULL).
    """
    if "lote_insumo" not in ctx.tablas:
        return
    _agregar_columna(conn, ctx, "lote_insumo", "codigo_lote", {"mysql": "VARCHAR(30) NULL", "sqlite": "VARCHAR(30)"})

    pendientes = conn.execute(text(
        "SELECT id_lote, id_insumo, numero_factura FROM lote_insumo "
        "WHERE codigo_lote IS NULL OR TRIM(codigo_lote) = '' ORDER BY id_lote"
    )).all()
    if pendientes:
        usados = {(i, (c or "").upper()) for i, c in conn.execute(
            text("SELECT id_insumo, codigo_lote FROM lote_insumo WHERE codigo_lote IS NOT NULL")).all()}
        for id_lote, id_insumo, factura in pendientes:
            codigo = ((factura or "").strip()[:30]) or f"L-{id_lote}"
            if (id_insumo, codigo.upper()) in usados:
                codigo = f"{codigo[:30 - len(str(id_lote)) - 1]}-{id_lote}"
            usados.add((id_insumo, codigo.upper()))
            conn.execute(text("UPDATE lote_insumo SET codigo_lote = :c WHERE id_lote = :i"), {"c": codigo, "i": id_lote})
        ctx.aplicados.append(f"lote_insumo.codigo_lote: {len(pendientes)} lote(s) con código tomado de la factura o L-{{id}}")

    if ctx.motor == "mysql":
        nulo = conn.execute(text(
            "SELECT IS_NULLABLE FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'lote_insumo' AND COLUMN_NAME = 'codigo_lote'"
        )).scalar()
        if nulo == "YES":
            conn.execute(text("ALTER TABLE lote_insumo MODIFY codigo_lote VARCHAR(30) NOT NULL"))
            ctx.aplicados.append("lote_insumo.codigo_lote: NOT NULL")
    if not _existe_indice(conn, "lote_insumo", "uq_lote_insumo_codigo"):
        conn.execute(text("CREATE UNIQUE INDEX uq_lote_insumo_codigo ON lote_insumo (id_insumo, codigo_lote)"))
        ctx.aplicados.append("lote_insumo: índice único (id_insumo, codigo_lote)")


def _paso_devoluciones_y_corte(conn: Connection, ctx: Contexto) -> None:
    """CP-FUN-18 (RF 9): columnas de devolución parcial y datos del corte de caja."""
    columnas = [
        ("detalle_venta", "cantidad_devuelta", {"mysql": "INT NOT NULL DEFAULT 0", "sqlite": "INTEGER NOT NULL DEFAULT 0"}),
        ("venta", "total_devuelto", {"mysql": "DECIMAL(10,2) NOT NULL DEFAULT 0", "sqlite": "DECIMAL(10,2) NOT NULL DEFAULT 0"}),
        ("corte_caja", "fecha_corte", {"mysql": "DATE NULL", "sqlite": "DATE"}),
        ("corte_caja", "ventas_efectivo", {"mysql": "DECIMAL(10,2) NULL", "sqlite": "DECIMAL(10,2)"}),
        ("corte_caja", "cancelaciones_efectivo", {"mysql": "DECIMAL(10,2) NULL", "sqlite": "DECIMAL(10,2)"}),
        ("corte_caja", "devoluciones_efectivo", {"mysql": "DECIMAL(10,2) NULL", "sqlite": "DECIMAL(10,2)"}),
    ]
    for tabla, columna, ddl in columnas:
        _agregar_columna(conn, ctx, tabla, columna, ddl)


def _paso_correo_opcional(conn: Connection, ctx: Contexto) -> None:
    """
    CP-FUN-01: usuario.correo pasa a ser opcional (NULL) y sigue siendo único si se captura.
    MySQL: MODIFY ... NULL. SQLite no permite quitar NOT NULL: se reconstruye la tabla usuario
    (mismas columnas e ids; las llaves foráneas de otras tablas apuntan al nombre "usuario").
    Las cadenas vacías se guardan como NULL.
    """
    if "usuario" not in ctx.tablas:
        return
    col = _columnas(conn, "usuario").get("correo")
    if col is None:
        return
    if not col["nullable"]:
        if ctx.motor == "mysql":
            conn.execute(text("ALTER TABLE usuario MODIFY correo VARCHAR(50) NULL"))
        else:
            conn.execute(text(
                "CREATE TABLE usuario__nuevo ("
                " id_usuario INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,"
                " nombre_usuario VARCHAR(50) NOT NULL UNIQUE,"
                " correo VARCHAR(50) UNIQUE,"
                " contrasena VARCHAR(100) NOT NULL,"
                " rol VARCHAR(30) NOT NULL,"
                " estado VARCHAR(20) DEFAULT 'Activo',"
                " fecha_registro TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
            ))
            conn.execute(text(
                "INSERT INTO usuario__nuevo (id_usuario, nombre_usuario, correo, contrasena, rol, estado, fecha_registro) "
                "SELECT id_usuario, nombre_usuario, correo, contrasena, rol, estado, fecha_registro FROM usuario"
            ))
            conn.execute(text("DROP TABLE usuario"))
            conn.execute(text("ALTER TABLE usuario__nuevo RENAME TO usuario"))
        ctx.aplicados.append("usuario.correo: ahora es opcional")
    r = conn.execute(text("UPDATE usuario SET correo = NULL WHERE correo IS NOT NULL AND TRIM(correo) = ''"))
    if r.rowcount:
        ctx.aplicados.append(f"usuario.correo: {r.rowcount} correo(s) vacío(s) guardados como NULL")


def _paso_costo_unitario_precision(conn: Connection, ctx: Contexto) -> None:
    """
    lote_insumo.costo_unitario: DECIMAL(10,2) -> DECIMAL(12,4). Es el precio por unidad de
    compra; con 2 decimales se perdían centavos de fracción y el tope era bajo.
    MySQL: MODIFY. SQLite no fija precisión en la columna (afinidad NUMERIC): el modelo ya
    lee y escribe 4 decimales, no hay nada que cambiar en el archivo.
    """
    if ctx.motor != "mysql" or "lote_insumo" not in ctx.tablas:
        return
    col = _columnas(conn, "lote_insumo").get("costo_unitario")
    if col is None:
        return
    escala = getattr(col["type"], "scale", None) or 0
    precision = getattr(col["type"], "precision", None) or 0
    if escala < 4 or precision < 12:
        conn.execute(text("ALTER TABLE lote_insumo MODIFY costo_unitario DECIMAL(12,4) NOT NULL"))
        ctx.aplicados.append("lote_insumo.costo_unitario: ahora DECIMAL(12,4)")


def _paso_version_sesion(conn: Connection, ctx: Contexto) -> None:
    """usuario.version_sesion: cerrar sesión o cambiar la contraseña invalida los tokens anteriores."""
    _agregar_columna(conn, ctx, "usuario", "version_sesion",
                     {"mysql": "INT NOT NULL DEFAULT 0", "sqlite": "INTEGER NOT NULL DEFAULT 0"})


MENSAJE_BITACORA = "La bitácora es de solo lectura"
TRIGGERS_BITACORA = {
    "trg_bitacora_no_update": "UPDATE",
    "trg_bitacora_no_delete": "DELETE",
}
AVISO_SIN_PERMISO_TRIGGER = (
    "No se pudieron crear los triggers que protegen la bitácora (RF 13): el usuario de MySQL no tiene "
    "permiso TRIGGER. El sistema funciona igual, pero la bitácora no queda bloqueada en la base de datos. "
    "Otórgalo con:  GRANT TRIGGER ON la_esquina_del_cafe.* TO 'usuario'@'localhost';  (ver README, "
    "sección «Usuario de MySQL dedicado»)."
)


def _paso_triggers_bitacora(conn: Connection, ctx: Contexto) -> None:
    """CP-IMP-03 (RF 13): la bitácora no se puede modificar ni borrar, tampoco desde fuera del sistema."""
    if "bitacora" not in ctx.tablas:
        return
    for nombre, operacion in TRIGGERS_BITACORA.items():
        if _existe_trigger(conn, ctx, nombre):
            continue
        if ctx.motor == "mysql":
            ddl = (f"CREATE TRIGGER {nombre} BEFORE {operacion} ON bitacora FOR EACH ROW "
                   f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '{MENSAJE_BITACORA}'")
        else:
            ddl = (f"CREATE TRIGGER IF NOT EXISTS {nombre} BEFORE {operacion} ON bitacora "
                   f"BEGIN SELECT RAISE(ABORT, '{MENSAJE_BITACORA}'); END")
        try:
            conn.execute(text(ddl))
        except Exception as error:   # p. ej. MySQL sin permiso TRIGGER: no se detiene el arranque
            if ctx.motor == "mysql":
                if AVISO_SIN_PERMISO_TRIGGER not in ctx.avisos:
                    ctx.avisos.append(AVISO_SIN_PERMISO_TRIGGER)
                logger.debug("Detalle al crear %s: %s", nombre, error)
                continue
            raise
        ctx.aplicados.append(f"bitacora: trigger {nombre} (bloquea {operacion})")


PASOS: List[Callable[[Connection, Contexto], None]] = [
    _paso_estados_lote,
    _paso_codigo_lote,
    _paso_triggers_bitacora,
    _paso_devoluciones_y_corte,
    _paso_correo_opcional,
    _paso_costo_unitario_precision,
    _paso_version_sesion,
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

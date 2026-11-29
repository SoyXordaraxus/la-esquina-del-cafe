
import os

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

# Obtener la dirección de conexión desde una variable de entorno
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError(
        "No se ha configurado la variable de entorno DATABASE_URL"
    )

ES_SQLITE = DATABASE_URL.startswith("sqlite")

# Crear la conexión (MySQL 8 o SQLite como plan B)
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    # SQLite: esperar hasta 15 s si otra transacción tiene la base bloqueada
    connect_args={"timeout": 15, "check_same_thread": False} if ES_SQLITE else {},
)

# SQLite (plan B): el driver no abre la transacción hasta el primer INSERT/UPDATE e ignora
# SELECT ... FOR UPDATE, así que dos cobros simultáneos podían leer el mismo saldo y
# vender de más. Cada transacción empieza con BEGIN IMMEDIATE (bloqueo de escritura
# desde el inicio): los cobros se serializan igual que con FOR UPDATE en MySQL (RF 7, RF 19).
if ES_SQLITE:
    @event.listens_for(engine, "connect")
    def _sqlite_sin_begin_automatico(conexion_dbapi, _registro):
        conexion_dbapi.isolation_level = None   # SQLAlchemy controla BEGIN/COMMIT

    @event.listens_for(engine, "begin")
    def _sqlite_begin_immediate(conexion):
        conexion.exec_driver_sql("BEGIN IMMEDIATE")

# Las fechas-hora se guardan en UTC (ver services/tiempo.py). En MySQL la columna
# TIMESTAMP y NOW() dependen de la zona de la sesión: se fija en UTC al conectar.
if engine.dialect.name == "mysql":
    @event.listens_for(engine, "connect")
    def _sesion_en_utc(conexion_dbapi, _registro):
        cursor = conexion_dbapi.cursor()
        cursor.execute("SET time_zone = '+00:00'")
        cursor.close()

# Crear las sesiones para consultar la base de datos
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

# Base utilizada por los modelos de SQLAlchemy
Base = declarative_base()


# Proporcionar una sesión a cada petición de FastAPI
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

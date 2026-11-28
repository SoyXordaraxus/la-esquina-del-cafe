"""
Prueba de CP-IMP-03 (RF 13): la bitácora es de solo lectura también en la base de datos.

  - Con la conexión de la app, UPDATE y DELETE sobre bitacora fallan con
    "La bitácora es de solo lectura"; INSERT funciona.
  - Los triggers se crean una sola vez (migraciones idempotentes) y viajan en el
    respaldo SQLite.
  - Nada del sistema hace UPDATE/DELETE sobre bitacora: las operaciones normales siguen
    registrando y el código no contiene sentencias que la modifiquen.

Uso (desde backend/):  python3 pruebas/prueba_bitacora_inmutable.py
Usa una base SQLite temporal (la versión MySQL del trigger está en migraciones.py y
estructura.sql; se verificó con MySQL 8, ver docs/CORRECCIONES_MATRIZ_PRUEBAS.md).
"""
import os
import re
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_bitacora.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select, text  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal, engine  # noqa: E402
from main import app  # noqa: E402
from migraciones import TRIGGERS_BITACORA, aplicar_migraciones  # noqa: E402
from models import Bitacora  # noqa: E402
from services import respaldos  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()


def intentar(sql):
    try:
        with engine.begin() as conn:
            conn.execute(text(sql))
        return None
    except Exception as error:
        return str(getattr(error, "orig", error))


def total():
    with SessionLocal() as db:
        return db.scalar(select(func.count(Bitacora.id_bitacora)))


print("== Triggers en la base")
with engine.connect() as conn:
    nombres = {n for (n,) in conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'bitacora'"))}
ok(set(TRIGGERS_BITACORA) <= nombres, f"existen {sorted(TRIGGERS_BITACORA)}")
ok(aplicar_migraciones(engine).aplicados == [], "volver a migrar no los duplica (idempotente)")

print("== UPDATE / DELETE bloqueados; INSERT permitido")
antes = total()
error = intentar("UPDATE bitacora SET detalle = 'alterado'")
ok(error is not None and "La bitácora es de solo lectura" in error, f"UPDATE -> {error}")
error = intentar("DELETE FROM bitacora")
ok(error is not None and "La bitácora es de solo lectura" in error, f"DELETE -> {error}")
ok(total() == antes, "no se alteró ningún registro")
with SessionLocal() as db:
    primero = db.scalars(select(Bitacora).order_by(Bitacora.id_bitacora)).first()
    primero.detalle = "cambio por ORM"
    try:
        db.commit()
        ok(False, "editar un registro con el ORM también se bloquea")
    except Exception:
        db.rollback()
        ok(True, "editar un registro con el ORM también se bloquea")
error = intentar("INSERT INTO bitacora (id_usuario, accion, detalle) VALUES (1, 'PRUEBA', 'insert permitido')")
ok(error is None and total() == antes + 1, f"INSERT funciona -> {error or 'ok'}")

print("== El sistema sigue registrando con normalidad")
c = TestClient(app)
login = c.post("/api/auth/login", json={"usuario": "admin@esquinadelcafe.mx", "contrasena": "admin123"})
A = {"Authorization": f"Bearer {login.json()['token']}"}
r = c.post("/api/ventas/cobrar", headers=A, json={"forma_pago": "Tarjeta", "detalles": [{"id_producto": 1, "cantidad": 1}]})
ok(login.status_code == 200 and r.status_code == 201, "login y venta funcionan con la bitácora protegida")
r = c.post(f"/api/ventas/{r.json()['id_venta']}/cancelar", headers=A, json={"motivo": "Error de captura"})
ok(r.status_code == 200, "cancelar una venta (escribe movimientos y bitácora) funciona")
respaldos.CARPETA_BACKUPS = Path(tempfile.mkdtemp())
r = c.post("/api/admin/respaldos/ejecutar", headers=A)
ok(r.status_code == 200, "generar un respaldo funciona (solo inserta en la bitácora)")
volcado = next(respaldos.CARPETA_BACKUPS.glob("respaldo_manual_*.sql")).read_text(encoding="utf-8")
ok(all(n in volcado for n in TRIGGERS_BITACORA), "el respaldo SQLite incluye los triggers (al restaurar siguen activos)")
ok(total() >= antes + 4, "las operaciones quedaron registradas")
bit = c.get("/api/admin/bitacora", headers=A).json()["registros"]
ok(bit and bit[0]["accion"] == "RESPALDO_DB", "la consulta de bitácora sigue funcionando")

print("== Nada del código modifica la bitácora")
patrones = [r"UPDATE\s+bitacora", r"DELETE\s+FROM\s+bitacora", r"TRUNCATE\s+(TABLE\s+)?bitacora",
            r"query\(Bitacora\)[^\n]*\.(delete|update)\(", r"(delete|update)\(Bitacora\)"]
encontrados = []
for archivo in list((RAIZ / "backend").rglob("*.py")):
    if "pruebas" in archivo.parts or "backups" in archivo.parts:
        continue
    contenido = archivo.read_text(encoding="utf-8")
    for p in patrones:
        if re.search(p, contenido, re.I):
            encontrados.append(f"{archivo.name}: {p}")
ok(not encontrados, f"sin UPDATE/DELETE/TRUNCATE sobre bitacora en el backend: {encontrados}")
modelos = (RAIZ / "backend" / "models.py").read_text(encoding="utf-8")
bloque = modelos[modelos.index("class Bitacora"):]
ok("CASCADE" not in bloque.upper(), "la FK de bitacora hacia usuario no borra en cascada")
estructura = (RAIZ / "backend" / "database" / "estructura.sql").read_text(encoding="utf-8")
ok(all(n in estructura for n in TRIGGERS_BITACORA) and "SIGNAL SQLSTATE '45000'" in estructura,
   "estructura.sql trae los triggers de MySQL")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

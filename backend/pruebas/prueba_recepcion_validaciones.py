"""
Prueba: Recepción rechaza costo no positivo y proveedor inexistente (bug exploratorio 13, CP-NFUN-15).

  - costo_unitario <= 0 -> 400 legible (SRS v1.3, RF 4 CA5: el costo debe ser mayor a cero);
    0.01 sí se acepta;
  - id_proveedor que no existe -> 400 legible (SQLite no revisa la llave foránea y MySQL la
    rechazaría con un error de integridad); sin proveedor (null) y un proveedor válido -> 201;
  - en ningún rechazo se crea el lote ni el movimiento.

Uso (desde backend/):  python3 pruebas/prueba_recepcion_validaciones.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_recepcion_validaciones.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import LoteInsumo, MovimientoInventario, Proveedor  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
cat = c.get("/api/almacen/catalogos", headers=K).json()
LECHE = next(i["id_insumo"] for i in cat["insumos"] if i["nombre"] == "Leche entera")
PROV = cat["proveedores"][0]["id_proveedor"]
CAD = str(hoy_local() + timedelta(days=10))
_n = iter(range(1, 1000))


def recibir(**extra):
    return c.post("/api/almacen/recepcion", headers=K, json={
        "id_insumo": LECHE, "codigo_lote": f"RV-{next(_n):03d}", "cantidad_ingresada": 1, "unidad_compra": "L",
        "costo_unitario": 22, "caducidad": CAD, **extra})


def conteos():
    with SessionLocal() as db:
        return (db.scalar(select(func.count(LoteInsumo.id_lote))), db.scalar(select(func.count(MovimientoInventario.id_movimiento))))


print("== Costo cero o negativo (CP-NFUN-15)")
antes = conteos()
for malo in (-1, -0.01, -22.5, 0, 0.0):
    r = recibir(costo_unitario=malo)
    ok(r.status_code == 400 and r.json()["detail"] == "El costo por unidad de compra debe ser mayor a $0.00.", f"costo {malo} -> 400: {r.json().get('detail')}")
ok(conteos() == antes, "no se creó ningún lote ni movimiento")
r = recibir(costo_unitario=0.01)
ok(r.status_code == 201, f"costo 0.01 -> 201: {r.status_code}")

print("== Proveedor")
with SessionLocal() as db:
    inexistente = (db.scalar(select(func.max(Proveedor.id_proveedor))) or 0) + 100
antes = conteos()
for malo in (inexistente, 0, -5):
    r = recibir(id_proveedor=malo)
    ok(r.status_code == 400 and r.json()["detail"].startswith("El proveedor seleccionado no existe."), f"id_proveedor {malo} -> 400: {r.json().get('detail')}")
ok(conteos() == antes, "no se creó ningún lote ni movimiento")
r = recibir(id_proveedor=None)
ok(r.status_code == 201, "sin proveedor (null) -> 201")
r = recibir(id_proveedor=PROV)
ok(r.status_code == 201, f"proveedor válido #{PROV} -> 201")
lote = next(l for l in c.get("/api/almacen/lotes", headers=K).json()["lotes"] if l["id_lote"] == r.json()["id_lote"])
ok(lote["proveedor"] == cat["proveedores"][0]["nombre"], f"el lote muestra el proveedor «{lote['proveedor']}»")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

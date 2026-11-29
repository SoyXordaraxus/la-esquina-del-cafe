"""
Prueba: POST /api/almacen/mermas no devuelve el costo al Cajero (bug exploratorio 16, RF 11.2).

La previsualización y la lista ya ocultaban el costo al Cajero, pero el registro devolvía
"costo_perdida". Ahora:
  - Cajero (merma chica, o grande con la contraseña del Administrador): la respuesta no trae
    ningún costo; la merma sí se guarda con su costo (lo ve el Administrador);
  - Administrador: la respuesta trae costo_perdida.
Se revisa recursivamente que ninguna respuesta del Cajero tenga claves con "costo".

Uso (desde backend/):  python3 pruebas/prueba_merma_sin_costo_cajero.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_merma_sin_costo.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Merma  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


def claves_con_costo(dato, ruta=""):
    if isinstance(dato, dict):
        return [f"{ruta}.{k}" for k in dato if "costo" in k.lower()] + \
               [x for k, v in dato.items() for x in claves_con_costo(v, f"{ruta}.{k}")]
    if isinstance(dato, list):
        return [x for i, v in enumerate(dato) for x in claves_con_costo(v, f"{ruta}[{i}]")]
    return []


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
lotes = c.get("/api/almacen/lotes", headers=K).json()["lotes"]
ok(not claves_con_costo(lotes), "la lista de lotes del Cajero no trae costos")
LOTE_CAFE = next(l["id_lote"] for l in lotes if l["insumo"] == "Café molido" and l["cantidad_disponible"] > 0)   # $350/kg

print("== Cajero")
r = c.post("/api/almacen/mermas", headers=K, json={"id_lote": LOTE_CAFE, "cantidad": 100, "motivo": "Derrame"})   # $35
ok(r.status_code == 200 and r.json()["mensaje"].startswith("Merma registrada"), f"merma chica -> 200: {r.json()}")
ok(not claves_con_costo(r.json()), f"la respuesta no trae costos: {list(r.json())}")
r = c.post("/api/almacen/mermas", headers=K, json={"id_lote": LOTE_CAFE, "cantidad": 400, "motivo": "Derrame",
                                                 "password_admin": "admin123"})   # $140, autorizada
ok(r.status_code == 200 and not claves_con_costo(r.json()), f"merma grande autorizada -> 200 sin costos: {list(r.json())}")
r = c.post("/api/almacen/mermas", headers=K, json={"id_lote": LOTE_CAFE, "cantidad": 400, "motivo": "Derrame"})
ok(r.status_code == 403 and not claves_con_costo(r.json()) and "$140" not in r.json()["detail"],
   "sin contraseña -> 403 que no revela el monto")
r = c.post("/api/almacen/mermas/previsualizar", headers=K, json={"id_lote": LOTE_CAFE, "cantidad": 400})
ok(not claves_con_costo(r.json()), "previsualizar (Cajero) sin costos")
r = c.get("/api/almacen/mermas", headers=K)
ok(not claves_con_costo(r.json()), "lista de mermas (Cajero) sin costos")
with SessionLocal() as db:
    costos = sorted(float(m.costo_perdida) for m in db.scalars(select(Merma).where(Merma.id_lote == LOTE_CAFE)))
ok(costos == [35.0, 140.0], f"las mermas sí se guardaron con su costo: {costos}")

print("== Administrador")
r = c.post("/api/almacen/mermas", headers=A, json={"id_lote": LOTE_CAFE, "cantidad": 10, "motivo": "Derrame"})
ok(r.status_code == 200 and r.json().get("costo_perdida") == 3.5, f"el Administrador sí recibe costo_perdida: {r.json().get('costo_perdida')}")
ok(any("costo_perdida" in m for m in c.get("/api/almacen/mermas", headers=A).json()["mermas"]), "y lo ve en la lista")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

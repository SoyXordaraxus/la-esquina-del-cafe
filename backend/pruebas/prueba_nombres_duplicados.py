"""
Prueba: nombres duplicados en Productos (e Insumos) (bug exploratorio 14).

  - Productos rechazan un nombre que ya existe sin distinguir mayúsculas ni espacios
    ("latte", "  LATTE ", "Café   americano", "CAFÉ AMERICANO"), igual que insumos (400);
  - al editar, el propio nombre no cuenta como duplicado; renombrar a uno ajeno sí;
  - los nombres se guardan con los espacios colapsados;
  - insumos usan la misma regla (antes "Leche   entera" o "AZÚCAR" pasaban: LOWER() de
    SQLite no convierte letras acentuadas).

Uso (desde backend/):  python3 pruebas/prueba_nombres_duplicados.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_nombres_duplicados.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
API = "/api/catalogos"
ins = {i["nombre"]: i for i in c.get(f"{API}/insumos", headers=A).json()["insumos"]}
prods = {p["nombre"]: p for p in c.get(f"{API}/productos", headers=A).json()["productos"]}
RECETA = [{"id_insumo": ins["Café molido"]["id_insumo"], "cantidad_necesaria": 18}]


def producto(nombre, metodo="post", id_producto=None):
    cuerpo = {"nombre": nombre, "categoria": "Bebidas calientes", "precio_venta": 40, "receta": RECETA}
    if metodo == "post":
        return c.post(f"{API}/productos", headers=A, json=cuerpo)
    return c.put(f"{API}/productos/{id_producto}", headers=A, json=cuerpo)


print("== Productos: alta con nombre repetido")
for repetido in ("Latte", "latte", "  LATTE ", "Café   americano", "CAFÉ AMERICANO", "café americano\t"):
    r = producto(repetido)
    ok(r.status_code == 400 and r.json()["detail"].startswith("Ya existe un producto registrado con ese nombre"),
       f"«{repetido}» -> 400: {r.json().get('detail')}")
r = producto("  Té   chai ")
ok(r.status_code == 201, "«  Té   chai » (nuevo) -> 201")
nombres = {p["nombre"] for p in c.get(f"{API}/productos", headers=A).json()["productos"]}
ok("Té chai" in nombres, "se guarda como «Té chai» (espacios colapsados)")
r = producto("TÉ CHAI")
ok(r.status_code == 400, "«TÉ CHAI» ya existe -> 400 (mayúscula acentuada)")

print("== Productos: edición")
CAPU = prods["Capuchino"]["id_producto"]
r = producto("capuchino", "put", CAPU)
ok(r.status_code == 200, "Capuchino conserva su propio nombre (con otras mayúsculas) -> 200")
r = producto(" LATTE", "put", CAPU)
ok(r.status_code == 400 and r.json()["detail"].startswith("Otro producto ya tiene ese nombre («Latte»)"),
   f"renombrar Capuchino a « LATTE» -> 400: {r.json().get('detail')}")

print("== Insumos: la misma regla")
base = {"categoria": "Varios", "unidad_medida": "g", "unidad_compra": "kg", "factor_conversion": 1000, "es_perecedero": False,
        "minimo_reposicion": 10}
for repetido in ("leche ENTERA", "Leche   entera", "AZÚCAR", " azúcar "):
    r = c.post(f"{API}/insumos", headers=A, json={**base, "nombre": repetido})
    ok(r.status_code == 400 and r.json()["detail"].startswith("Ya existe un insumo registrado con ese nombre"),
       f"insumo «{repetido}» -> 400: {r.json().get('detail')}")
leche = ins["Leche entera"]
cuerpo = {k: leche[k] for k in ("categoria", "unidad_medida", "unidad_compra", "factor_conversion", "es_perecedero", "minimo_reposicion")}
r = c.put(f"{API}/insumos/{ins['Azúcar']['id_insumo']}", headers=A,
          json={**{k: ins["Azúcar"][k] for k in cuerpo}, "nombre": "LECHE  ENTERA"})
ok(r.status_code == 400 and r.json()["detail"].startswith("Otro insumo ya tiene ese nombre"), "renombrar Azúcar a «LECHE  ENTERA» -> 400")
r = c.put(f"{API}/insumos/{leche['id_insumo']}", headers=A, json={**cuerpo, "nombre": "leche entera"})
ok(r.status_code == 200, "Leche entera conserva su propio nombre -> 200")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

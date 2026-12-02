"""
Prueba de los campos de dinero con centavos.

Antes, productos.html tenía #prod-precio con step="0.50" min="1": el navegador no dejaba
capturar precios como $45.90 o $39.99. Lo mismo con el efectivo recibido y el efectivo
contado del corte (step="0.50"): no se podían capturar monedas de 10 y 20 centavos.

  - Todos los campos de dinero usan step="0.01" (precio: min="0.01", igual que el backend).
  - Ningún <input type="number"> de las pantallas usa step="0.50".
  - El backend acepta $45.90 y $39.99 como precio, y cobra con $50.30 recibidos.

Uso (desde backend/):  python3 pruebas/prueba_montos_centavos.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import re
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_montos_centavos.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


FRONT = RAIZ / "frontend"


def atributos(archivo, id_campo):
    html = (FRONT / archivo).read_text(encoding="utf-8")
    m = re.search(r'<input\b[^>]*\bid="' + re.escape(id_campo) + r'"[^>]*>', html)
    return dict(re.findall(r'(\w+)="([^"]*)"', m.group(0))) if m else {}


print("== Pantallas: campos de dinero con centavos")
precio = atributos("productos.html", "prod-precio")
ok(precio.get("step") == "0.01" and precio.get("min") == "0.01", f"productos.html #prod-precio: step/min 0.01 ({precio})")
for archivo, campo, desc in (("caja.html", "input-recibido", "efectivo recibido"),
                             ("caja.html", "corte-fisico-caja", "efectivo contado (Caja)"),
                             ("ventas.html", "corte-fisico", "efectivo contado (Ventas)")):
    a = atributos(archivo, campo)
    ok(a.get("step") == "0.01" and a.get("min") == "0", f"{archivo} #{campo} ({desc}): step 0.01 ({a})")

for html in sorted(FRONT.glob("*.html")):
    texto = html.read_text(encoding="utf-8")
    numeros = re.findall(r'<input\b[^>]*type="number"[^>]*>', texto)
    malos = [n for n in numeros if re.search(r'step="0?\.50?"', n)]
    ok(not malos, f"{html.name}: ningún campo numérico con step 0.50 ({len(numeros)} campos)")

print("== Backend: precios y efectivo con centavos")
seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
ins = {i["nombre"]: i["id_insumo"] for i in c.get("/api/catalogos/insumos", headers=A).json()["insumos"]}
ids = {}
for nombre, valor in (("Té de canela", 45.90), ("Galleta de avena", 39.99)):
    r = c.post("/api/catalogos/productos", headers=A, json={
        "nombre": nombre, "categoria": "Alimentos", "precio_venta": valor,
        "receta": [{"id_insumo": ins["Azúcar"], "cantidad_necesaria": 5}]})
    ok(r.status_code == 201, f"alta con precio ${valor:.2f} -> {r.status_code} {r.json().get('detail', '')}")
    ids[nombre] = r.json().get("id_producto")
productos = {p["id_producto"]: p for p in c.get("/api/catalogos/productos", headers=A).json()["productos"]}
ok(productos[ids["Té de canela"]]["precio_venta"] == 45.90 and productos[ids["Galleta de avena"]]["precio_venta"] == 39.99,
   "los precios se guardan con sus centavos")

r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 50.30,
                                                   "detalles": [{"id_producto": ids["Té de canela"], "cantidad": 1}]})
ok(r.status_code == 201, f"cobro de $45.90 con $50.30 recibidos (monedas de 10 y 20 centavos) -> {r.status_code}")
cambio = r.json().get("cambio")
ok(cambio is None or round(cambio, 2) == 4.40, f"cambio = $4.40 ({cambio})")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

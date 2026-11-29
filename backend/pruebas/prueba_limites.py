"""
Prueba de los máximos de los números capturados (bug exploratorio 12).

Un valor que no cabe en su columna DECIMAL de MySQL (modo estricto) terminaba en un 500.
Ahora services/limites.py los valida antes de escribir, con mensaje legible (400):
monto recibido, cantidades de recepción, precio, costo, factor, mínimo, receta, cantidad por
venta, total, efectivo del corte y costos calculados (merma/PEPS). También NaN/Infinity.
Los valores en el máximo sí se aceptan. Ninguna respuesta es 500.

Uso (desde backend/):  python3 pruebas/prueba_limites.py
Usa una base SQLite temporal, o DATABASE_URL si se define (vacía; p. ej. MySQL de pruebas,
donde el desbordamiento de una columna sí es un error).
"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_limites.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []
respuestas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
ins = {i["nombre"]: i for i in c.get("/api/catalogos/insumos", headers=A).json()["insumos"]}
CAD = str(hoy_local() + timedelta(days=30))
_n = iter(range(1, 10000))


def guardar(r):
    respuestas.append(r)
    return r


def detalle(r):
    try:
        return r.json().get("detail")
    except Exception:
        return r.text[:120]


def recibir(cantidad, unidad="kg", costo=10, insumo="Harina de trigo", crudo=None):
    if crudo is not None:
        return guardar(c.post("/api/almacen/recepcion", headers={**A, "Content-Type": "application/json"}, content=crudo))
    return guardar(c.post("/api/almacen/recepcion", headers=A, json={
        "id_insumo": ins[insumo]["id_insumo"], "codigo_lote": f"LIM-{next(_n)}", "cantidad_ingresada": cantidad,
        "unidad_compra": unidad, "costo_unitario": costo, "caducidad": CAD}))


def rechaza(r, fragmento, desc):
    ok(r.status_code == 400 and fragmento in str(detalle(r)), f"{desc} -> 400: {detalle(r)}")


print("== Recepción: cantidades y costo")
rechaza(recibir(1e12), "no puede ser mayor a 10,000,000", "cantidad 1,000,000,000,000 kg")
rechaza(recibir(10_001), "el máximo por lote es 10,000,000 g", "10,001 kg (= 10,001,000 g)")
r = recibir(10_000)
ok(r.status_code == 201 and r.json()["cantidad_guardada"] == 10_000_000, f"10,000 kg (= 10,000,000 g, el máximo) -> 201: {r.status_code}")
rechaza(recibir(1, costo=1e9), "no puede ser mayor a $1,000,000.00", "costo $1,000,000,000 por kg")
r = recibir(1, costo=1_000_000)
ok(r.status_code == 201, f"costo $1,000,000.00 (el máximo) -> 201: {r.status_code}")
ID_ID = ins["Harina de trigo"]["id_insumo"]
rechaza(recibir(None, crudo=f'{{"id_insumo": {ID_ID}, "codigo_lote": "LIM-INF", "cantidad_ingresada": 1, "unidad_compra": "kg", '
                       f'"costo_unitario": Infinity, "caducidad": "{CAD}"}}'), "no es un número válido", "costo Infinity")
rechaza(recibir(None, crudo=f'{{"id_insumo": {ID_ID}, "codigo_lote": "LIM-NAN", "cantidad_ingresada": NaN, "unidad_compra": "kg", '
                       f'"costo_unitario": 1, "caducidad": "{CAD}"}}'), "no es un número válido", "cantidad NaN")

print("== Catálogo: precio, receta, factor y mínimo")
base_prod = {"nombre": "Prod límite", "categoria": "Alimentos", "precio_venta": 10,
             "receta": [{"id_insumo": ins["Huevo"]["id_insumo"], "cantidad_necesaria": 1}]}
rechaza(guardar(c.post("/api/catalogos/productos", headers=A, json={**base_prod, "precio_venta": 1e9})),
        "no puede ser mayor a $100,000.00", "precio $1,000,000,000")
rechaza(guardar(c.post("/api/catalogos/productos", headers=A, json={**base_prod, "receta": [
    {"id_insumo": ins["Huevo"]["id_insumo"], "cantidad_necesaria": 1e7}]})), "no puede ser mayor a 100,000", "receta con 10,000,000 pza")
r = guardar(c.post("/api/catalogos/productos", headers=A, json={**base_prod, "nombre": "Pastel de bodas", "precio_venta": 100_000}))
ok(r.status_code == 201, f"precio $100,000.00 (el máximo) -> 201: {r.status_code}")
ID_CARO = r.json().get("id_producto")
base_ins = {"nombre": "Insumo límite", "categoria": "Varios", "unidad_medida": "g", "unidad_compra": "kg", "factor_conversion": 1000,
            "es_perecedero": False, "minimo_reposicion": 10}
rechaza(guardar(c.post("/api/catalogos/insumos", headers=A, json={**base_ins, "factor_conversion": 1e7})), "no puede ser mayor a 100,000",
        "factor 10,000,000")
rechaza(guardar(c.post("/api/catalogos/insumos", headers=A, json={**base_ins, "factor_conversion": 0.00001})), "no puede ser menor a 0.0001",
        "factor 0.00001 (se guardaría como 0)")
rechaza(guardar(c.post("/api/catalogos/insumos", headers=A, json={**base_ins, "minimo_reposicion": 1e12})), "no puede ser mayor a 10,000,000",
        "mínimo 1,000,000,000,000")

print("== Cobro: monto recibido, cantidad y total")
prods = {p["nombre"]: p["id_producto"] for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]}


def cobrar(monto, cantidad=1, producto="Café americano"):
    return guardar(c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": monto,
                                                                 "detalles": [{"id_producto": prods[producto], "cantidad": cantidad}]}))


rechaza(cobrar(1e12), "no puede ser mayor a $100,000.00", "monto recibido $1,000,000,000,000")
r = cobrar(100_000)
ok(r.status_code == 201 and r.json().get("cambio") == 99_965.0, f"monto $100,000.00 (el máximo) -> 201, cambio {r.json().get('cambio')}")
rechaza(cobrar(100, cantidad=1000), "no puede ser mayor a 999", "1000 cafés en un renglón")
rechaza(cobrar(100, cantidad=10**15), "no puede ser mayor a 999", "10^15 cafés (no cabría en INT)")
r = guardar(c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Tarjeta externa",
                                                          "detalles": [{"id_producto": ID_CARO, "cantidad": 11}]}))
rechaza(r, "El total de la venta no puede ser mayor a $1,000,000.00", "11 pasteles de $100,000 con tarjeta")

print("== Costos calculados (merma) que no cabrían en DECIMAL(10,2)")
r = guardar(c.post("/api/catalogos/insumos", headers=A, json={**base_ins, "nombre": "Azafrán (hebra)", "unidad_medida": "g",
                                                              "unidad_compra": "pza", "factor_conversion": 0.0001}))
ok(r.status_code == 201, "insumo con factor 0.0001 (1 pza = 0.0001 g)")
ins = {i["nombre"]: i for i in c.get("/api/catalogos/insumos", headers=A).json()["insumos"]}
r = recibir(10_000_000, unidad="pza", costo=1_000_000, insumo="Azafrán (hebra)")
ok(r.status_code == 201 and r.json()["cantidad_guardada"] == 1000, f"10,000,000 pza = 1000 g a $1,000,000/pza: {r.status_code}")
r = guardar(c.post("/api/almacen/mermas", headers=A, json={"id_lote": r.json()["id_lote"], "cantidad": 1, "motivo": "Derrame"}))
rechaza(r, "El costo de la merma excede el máximo", "merma de 1 g ($10,000,000,000)")

print("== Corte: efectivo contado")
rechaza(guardar(c.post("/api/ventas/corte/cerrar", headers=K, json={"efectivo_fisico": 1e12})),
        "no puede ser mayor a $10,000,000.00", "efectivo contado $1,000,000,000,000")

print("== Red de seguridad: un DataError de la base de datos responde 400 legible")
import asyncio  # noqa: E402
from sqlalchemy.exc import DataError  # noqa: E402
import main  # noqa: E402
resp = asyncio.run(main.valor_fuera_de_rango(None, DataError("INSERT ...", {}, Exception("(1264, \"Out of range value for column 'total'\")"))))
ok(resp.status_code == 400 and b"demasiado grande" in resp.body, f"DataError -> {resp.status_code}: {resp.body.decode()[:90]}")

print("== Nunca 500")
ok(all(r.status_code < 500 for r in respuestas), f"{len(respuestas)} peticiones, ninguna con 500: {[r.status_code for r in respuestas if r.status_code >= 500]}")
ok(all(isinstance(detalle(r), str) and "Traceback" not in detalle(r) for r in respuestas if r.status_code >= 400),
   "todos los rechazos traen un mensaje de texto")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

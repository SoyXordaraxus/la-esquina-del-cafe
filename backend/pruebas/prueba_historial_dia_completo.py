"""
Prueba del historial de ventas de un día con más de 100 tickets.

Antes, al filtrar por fecha, /api/ventas/historial y /api/ventas/resumen tomaban solo
las últimas 100 ventas del día: con más tickets las tarjetas (brutas, cancelaciones y
devoluciones, netas) no cuadraban con el corte de caja ni con el reporte de ventas.

  - Con ?fecha=: la lista trae TODAS las ventas del día y las tarjetas suman el día
    completo (aunque se mande ?limite=).
  - Las tarjetas coinciden con el corte de caja y con el reporte de ventas de ese día,
    incluidas una cancelación y una devolución en ventas viejas (fuera de las últimas 100).
  - Sin fecha ("Últimas 100") se queda igual: máximo 100 por omisión.
  - historial_ventas.js pinta la tabla de 100 en 100 con "Mostrar más".

Uso (desde backend/):  python3 pruebas/prueba_historial_dia_completo.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_historial_dia.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
HOY = str(hoy_local())
disponibles = c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]
# El producto con más porciones disponibles, para cobrar muchos tickets sin quedarse sin stock
PROD = max(disponibles, key=lambda p: p["max_porciones"])
TOTAL_TICKETS = 130
print(f"Producto: {PROD['nombre']} (${PROD['precio']}, {PROD['max_porciones']} porciones)")
ok(PROD["max_porciones"] >= TOTAL_TICKETS, f"hay stock para {TOTAL_TICKETS} tickets")


def cobrar(forma):
    cuerpo = {"forma_pago": forma, "detalles": [{"id_producto": PROD["id_producto"], "cantidad": 1}]}
    if forma == "Efectivo":
        cuerpo["monto_recibido"] = 1000
    r = c.post("/api/ventas/cobrar", headers=K, json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id_venta"]


ids = [cobrar("Tarjeta" if i % 10 == 9 else "Efectivo") for i in range(TOTAL_TICKETS)]

# Cancelación y devolución en ventas VIEJAS del día (quedan fuera de las últimas 100)
primera_efectivo = ids[0]
r = c.post(f"/api/ventas/{primera_efectivo}/cancelar", headers=A, json={"motivo": "Error de captura"})
ok(r.status_code == 200, f"cancelar la venta #{primera_efectivo} (la primera del día) -> {r.status_code}")
segunda = ids[1]
detalle = c.get(f"/api/ventas/{segunda}", headers=A).json()["detalles"][0]
r = c.post(f"/api/ventas/{segunda}/devolver", headers=A,
           json={"motivo": "Devolución del cliente", "renglones": [{"id_detalle": detalle["id_detalle"], "cantidad": 1}]})
ok(r.status_code == 200, f"devolver la venta #{segunda} (la segunda del día) -> {r.status_code}")

print(f"== Día con {TOTAL_TICKETS} tickets: lista completa")
lista = c.get(f"/api/ventas/historial?fecha={HOY}", headers=A).json()
ok(len(lista) == TOTAL_TICKETS, f"historial?fecha= trae todas las ventas del día ({len(lista)})")
ok({v["id_venta"] for v in lista} == set(ids), "están todas, incluidas las más viejas")
ok([v["id_venta"] for v in lista] == sorted(ids, reverse=True), "más recientes primero")
lista_lim = c.get(f"/api/ventas/historial?fecha={HOY}&limite=5", headers=A).json()
ok(len(lista_lim) == TOTAL_TICKETS, f"con fecha se ignora ?limite= ({len(lista_lim)})")

print("== Tarjetas = todo el día")
res = c.get(f"/api/ventas/resumen?fecha={HOY}", headers=A).json()
precio = PROD["precio"]
ok(res["tickets"] == TOTAL_TICKETS, f"tickets = {res['tickets']}")
ok(res["brutas"] == round(precio * TOTAL_TICKETS, 2), f"brutas = {TOTAL_TICKETS} × ${precio} -> ${res['brutas']}")
ok(res["cancelaciones_devoluciones"] == round(precio * 2, 2),
   f"cancelaciones y devoluciones incluyen las de ventas viejas -> ${res['cancelaciones_devoluciones']}")
ok(res["netas"] == round(precio * (TOTAL_TICKETS - 2), 2), f"netas -> ${res['netas']}")
res_lim = c.get(f"/api/ventas/resumen?fecha={HOY}&limite=5", headers=A).json()
ok(res_lim == res, "con fecha el resumen ignora ?limite=")

print("== Coinciden con el corte de caja y el reporte de ventas")
corte = c.get(f"/api/ventas/corte?fecha={HOY}", headers=A).json()
ok(round(corte["efectivo_esperado"] + corte["ventas_tarjeta_netas"], 2) == res["netas"],
   f"corte: efectivo esperado ${corte['efectivo_esperado']} + tarjeta ${corte['ventas_tarjeta_netas']} = netas ${res['netas']}")
ok(round(corte["cancelaciones_efectivo"] + corte["devoluciones_efectivo"], 2) == res["cancelaciones_devoluciones"],
   "corte: cancelaciones + devoluciones en efectivo = tarjeta de deducciones")
rep = c.get(f"/api/admin/reportes?tipo=ventas&fecha_inicio={HOY}&fecha_fin={HOY}", headers=A).json()["resumen"]
ok(rep["brutas"] == res["brutas"], f"reporte: brutas ${rep['brutas']} = ${res['brutas']}")
ok(rep["cancelaciones"] == res["cancelaciones_devoluciones"], f"reporte: cancelaciones y devoluciones ${rep['cancelaciones']}")
ok(rep["netas"] == res["netas"], f"reporte: netas ${rep['netas']} = ${res['netas']}")

print("== Sin fecha (\"Últimas 100\") se queda igual")
ultimas = c.get("/api/ventas/historial", headers=A).json()
ok(len(ultimas) == 100 and ultimas[0]["id_venta"] == max(ids), f"historial sin fecha: últimas 100 ({len(ultimas)})")
ok(c.get("/api/ventas/resumen", headers=A).json()["tickets"] == 100, "resumen sin fecha: las mismas 100")
ok(len(c.get("/api/ventas/historial?limite=999", headers=A).json()) == TOTAL_TICKETS, "sin fecha el máximo sigue en 500")
ok(c.get(f"/api/ventas/historial?fecha={HOY}", headers=K).status_code == 403, "cajero -> 403")

print("== Pantalla: tabla de 100 en 100 con «Mostrar más»")
js = (RAIZ / "frontend" / "js" / "historial_ventas.js").read_text(encoding="utf-8")
html = (RAIZ / "frontend" / "ventas.html").read_text(encoding="utf-8")
ok("VENTAS_POR_PAGINA = 100" in js and "btn-mas-ventas" in js and 'id="btn-mas-ventas"' in html,
   "historial_ventas.js pagina la tabla con «Mostrar más»")
ok("limite=" not in js, "la pantalla no manda ?limite= (con fecha, el API trae el día completo)")
ok("Últimas 100" in html, "el botón «Últimas 100» sigue igual")

print()
if fallas:
    print(f"{len(fallas)} FALLA(S)")
    sys.exit(1)
print("Todas las pruebas del historial del día completo pasaron.")

"""
Prueba: RI 3 / RF 10 (SRS v1.2) — semáforo con umbral mínimo 0.

RF 10: "Un insumo requiere reabastecimiento cuando sus existencias vigentes son menores o
iguales a su umbral mínimo." RI 3: verde > 120 %, amarillo > 100 % y hasta 120 %, rojo <= 100 %.
RF 2 CA2: el umbral mínimo puede ser 0.

Antes, con mínimo 0 se usaba 100 % y se pintaba ROJO aunque hubiera existencias, mientras el
Panel no lo marcaba como bajo mínimo. Ahora:
  - mínimo 0 y existencias > 0 -> verde ("Existencias suficientes"), sin alerta en el Panel;
  - mínimo 0 y existencias = 0 -> rojo (0 <= 0), con alerta "Stock bajo" en el Panel;
  - el porcentaje no se inventa: null en el API y "Sin mínimo" en semaforo.js.

Uso (desde backend/):  python3 pruebas/prueba_semaforo_minimo_cero.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_semaforo_minimo_cero.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402
from services.panel_service import calcular_estado_semaforo  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


print("== calcular_estado_semaforo con mínimo 0")
r = calcular_estado_semaforo(5, 0)
ok(r["color"] == "verde" and r["etiqueta"] == "Existencias suficientes", f"5 / 0 -> verde: {r}")
ok(r["porcentaje"] is None and r.get("sin_minimo") is True, "5 / 0 -> sin porcentaje (no se inventa un 100 %)")
r = calcular_estado_semaforo(0.01, 0)
ok(r["color"] == "verde", f"0.01 / 0 -> verde: {r}")
r = calcular_estado_semaforo(0, 0)
ok(r["color"] == "rojo" and r["porcentaje"] is None, f"0 / 0 -> rojo (0 <= 0, RF 10): {r}")
print("== Con mínimo > 0 no cambia (RI 3)")
for actual, minimo, color, pct in ((121, 100, "verde", 121), (120, 100, "amarillo", 120), (101, 100, "amarillo", 101),
                                   (100, 100, "rojo", 100), (0, 100, "rojo", 0)):
    r = calcular_estado_semaforo(actual, minimo)
    ok(r["color"] == color and r["porcentaje"] == pct and "sin_minimo" not in r, f"{actual}/{minimo} -> {color} {pct} %")

print("== API: Semáforo y Panel coinciden")
seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
for nombre in ("Servilletas sin mínimo", "Popotes sin mínimo"):
    r = c.post("/api/catalogos/insumos", headers=A, json={"nombre": nombre, "categoria": "Desechables", "unidad_medida": "pza",
                                                          "unidad_compra": "paq", "factor_conversion": 100, "es_perecedero": False,
                                                          "minimo_reposicion": 0})
    ok(r.status_code == 201, f"alta de «{nombre}» con umbral mínimo 0 (RF 2 CA2)")
ids = {i["nombre"]: i["id_insumo"] for i in c.get("/api/catalogos/insumos", headers=A).json()["insumos"]}
r = c.post("/api/almacen/recepcion", headers=A, json={"id_insumo": ids["Servilletas sin mínimo"], "codigo_lote": "SV-021226",
                                                    "cantidad_ingresada": 2, "unidad_compra": "paq", "costo_unitario": 30})
ok(r.status_code == 201, "recepción de 2 paq (200 pza) de servilletas")

sem = {p["nombre"]: p for p in c.get("/api/inventario/semaforo", headers=A).json()["productos"]}
alertas = {a["insumo"] for a in c.get("/api/dashboard/resumen", headers=A).json()["alertas"] if a["nivel_alerta"] == "stock_bajo"}
serv, pop = sem["Servilletas sin mínimo"], sem["Popotes sin mínimo"]
ok(serv["semaforo"]["color"] == "verde" and serv["semaforo"]["porcentaje"] is None,
   f"Servilletas (200 pza, mínimo 0) -> verde sin porcentaje: {serv['semaforo']}")
ok("Servilletas sin mínimo" not in alertas, "y el Panel NO la marca como bajo mínimo")
ok(pop["semaforo"]["color"] == "rojo" and pop["semaforo"]["porcentaje"] is None,
   f"Popotes (0 pza, mínimo 0) -> rojo: {pop['semaforo']}")
ok("Popotes sin mínimo" in alertas, "y el Panel SÍ la marca como bajo mínimo (0 <= 0)")
# Coherencia general: rojo en el Semáforo <=> alerta de stock bajo en el Panel
rojos = {n for n, p in sem.items() if p["semaforo"]["color"] == "rojo"}
ok(rojos == alertas, f"todo insumo rojo en el Semáforo es bajo mínimo en el Panel y viceversa "
                     f"(solo Semáforo: {rojos - alertas}, solo Panel: {alertas - rojos})")

print("== semaforo.js: 'Sin mínimo' en lugar de un porcentaje")
menu = (RAIZ / "frontend" / "js" / "menu.js").read_text(encoding="utf-8")
escapar = menu[menu.index("function escaparHtml"):menu.index("\n}\n", menu.index("function escaparHtml")) + 3]
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argEscapar, argDatos, argId, raiz] = process.argv.slice(-4);
const elementos = {};
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: id.startsWith("filtro-") ? "todas" : "", style: {},
  classList: { add() {}, remove() {} }, addEventListener() {} };
const ctx = { console, setTimeout() {}, setInterval() {}, window: { addEventListener() {} },
  document: { addEventListener() {}, getElementById: el, querySelectorAll: () => [], visibilityState: "visible" },
  fetch: async () => ({ ok: true, status: 200, json: async () => JSON.parse(argDatos) }), API_BASE: "", abrirModal() {} };
vm.createContext(ctx);
vm.runInContext(argEscapar, ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/semaforo.js", "utf8"), ctx);
(async () => {
  await vm.runInContext("cargarInventario()", ctx);
  vm.runInContext(`verDetalleProducto(${argId})`, ctx);
  console.log(JSON.stringify({ tarjetas: el("grid-productos").innerHTML, modal: el("modal-prod-contenido").innerHTML }));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de semaforo.js)")
else:
    datos = c.get("/api/inventario/semaforo", headers=A).json()
    salida = subprocess.run([NODE, "-e", SCRIPT, escapar, json.dumps(datos), str(serv["id"]), str(RAIZ)],
                            capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        tarjetas = res["tarjetas"].split('<article class="prod-card ')[1:]
        t_serv = next(t for t in tarjetas if "Servilletas sin mínimo" in t)
        t_pop = next(t for t in tarjetas if "Popotes sin mínimo" in t)
        ok(t_serv.startswith("verde") and "Sin mínimo" in t_serv and "%" not in t_serv,
           "tarjeta de Servilletas: verde y «Sin mínimo» (sin %)")
        ok(t_pop.startswith("rojo") and "Sin mínimo" in t_pop and "%" not in t_pop, "tarjeta de Popotes: roja y «Sin mínimo»")
        ok("null" not in res["tarjetas"] and "undefined" not in res["tarjetas"], "ninguna tarjeta dice null ni undefined")
        ok(any("% del mínimo" in t for t in tarjetas), "los insumos con mínimo > 0 siguen mostrando «% del mínimo»")
        ok("Sin mínimo (Existencias suficientes)" in res["modal"] and "null" not in res["modal"],
           f"detalle: «Nivel actual: Sin mínimo (Existencias suficientes)»")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

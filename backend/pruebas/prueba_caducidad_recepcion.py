"""
Prueba de la columna Caducidad en la tabla de lotes de Recepción: los lotes de insumos no
perecederos (caducidad null en el API) se muestran como "No perecedero", nunca "null".

Uso (desde backend/):  python3 pruebas/prueba_caducidad_recepcion.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_caducidad_recepcion.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
c = TestClient(app)
token = c.post("/api/auth/login", json={"usuario": "admin@esquinadelcafe.mx", "contrasena": "admin123"}).json()["token"]
A = {"Authorization": f"Bearer {token}"}
cat = c.get("/api/almacen/catalogos", headers=A).json()
arroz = next(i for i in cat["insumos"] if i["nombre"] == "Arroz a granel")
r = c.post("/api/almacen/recepcion", headers=A, json={"id_insumo": arroz["id_insumo"], "codigo_lote": "AR-291126",
                                                    "cantidad_ingresada": 2, "unidad_compra": "kg", "costo_unitario": 30})
ok(r.status_code == 201, f"recepción de un insumo no perecedero sin caducidad -> {r.status_code} {r.text[:120]}")
lotes = c.get("/api/almacen/lotes", headers=A).json()
sin_cad = [l for l in lotes["lotes"] if l["caducidad"] is None]
con_cad = [l for l in lotes["lotes"] if l["caducidad"]]
ok(sin_cad and con_cad, f"el API trae lotes con y sin caducidad ({len(con_cad)} / {len(sin_cad)})")

NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 2], lotes = JSON.parse(process.argv[process.argv.length - 1]);
const elementos = {};
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", value: "", textContent: "", style: {}, required: false,
  addEventListener() {}, reset() {}, focus() {} };
const ctx = { console, URLSearchParams, setTimeout() {}, document: { addEventListener() {}, getElementById: el },
  window: { location: { search: "" } }, API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(),
  mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
  fetch: async () => ({ ok: true, status: 200, json: async () => lotes }) };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/recepcion.js", "utf8"), ctx);
vm.runInContext("cargarTablaLotes()", ctx).then(() => console.log(JSON.stringify({ html: el("tabla-lotes-body").innerHTML })));
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de recepcion.js)")
else:
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ), json.dumps(lotes)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-500:])
    else:
        html = json.loads(salida.stdout.strip().splitlines()[-1])["html"]
        celdas = [fila.split("<td")[6] for fila in html.split("<tr")[1:]]   # 6.ª columna: Caducidad
        ok(len(celdas) == len(lotes["lotes"]), f"una fila por lote ({len(celdas)})")
        ok(">null<" not in html and "null" not in "".join(celdas), "ninguna celda de Caducidad dice null")
        ok(sum("No perecedero" in x for x in celdas) == len(sin_cad), f"{len(sin_cad)} lote(s) no perecedero(s) -> 'No perecedero'")
        ok(all(l["caducidad"] in html for l in con_cad), "los perecederos muestran su fecha de caducidad")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

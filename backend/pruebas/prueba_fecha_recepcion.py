"""
Prueba: RF 4.1 CA1 (SRS v1.2) — fecha de recepción visible y no editable.

"El sistema asigna como fecha de recepción la fecha y hora del reloj del sistema al guardar.
Ningún usuario puede editarla. CA1: el campo fecha de recepción se muestra sin opción de edición."

  - recepcion.html muestra "Fecha de recepción" como texto (no input/select/textarea, sin
    contenteditable) con la nota de que la asigna el sistema.
  - recepcion.js la llena con la fecha y hora del negocio, la refresca con un temporizador y
    NO la manda al backend.
  - El backend ignora cualquier fecha que se le mande: guarda la del reloj del sistema.
  - La tabla "Lotes registrados en almacén (PEPS)" tiene la columna "Fecha de recepción".

Uso (desde backend/):  python3 pruebas/prueba_fecha_recepcion.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_fecha_recepcion.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402
from services import tiempo  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


FRONT = RAIZ / "frontend"
html = (FRONT / "recepcion.html").read_text(encoding="utf-8")
js = (FRONT / "js" / "recepcion.js").read_text(encoding="utf-8")

print("== recepcion.html")
form = html[html.index('<form id="form-recepcion"'):html.index("</form>")]
ok("Fecha de recepción" in form, "el formulario 'Nueva entrada de lote' muestra 'Fecha de recepción'")
m = re.search(r'<(\w+)[^>]*id="rec-fecha-recepcion"[^>]*>', form)
ok(m is not None and m.group(1).lower() not in ("input", "select", "textarea"),
   f"la fecha de recepción no es un control editable (<{m.group(1) if m else '?'}>)")
ok(m is not None and "contenteditable" not in m.group(0).lower(), "sin contenteditable")
ok(not re.search(r'<input[^>]*(fecha_entrada|fecha-recepcion|fecha_recepcion)', form, re.I),
   "no hay ningún input de fecha de recepción en el formulario")
ok("La asigna el sistema" in form, "nota: la asigna el sistema al guardar")
tabla = html[html.index("Lotes registrados en almacén (PEPS)"):]
ok("<th" in tabla and "Fecha de recepción</th>" in tabla, "la tabla de lotes tiene la columna 'Fecha de recepción'")

print("== Backend: la fecha la pone el reloj del sistema")
seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
cat = c.get("/api/almacen/catalogos", headers=A).json()
arroz = next(i for i in cat["insumos"] if i["nombre"] == "Arroz a granel")
antes = tiempo.ahora_local().replace(tzinfo=None, second=0, microsecond=0)
r = c.post("/api/almacen/recepcion", headers=A, json={
    "id_insumo": arroz["id_insumo"], "codigo_lote": "FR-021226", "cantidad_ingresada": 1, "unidad_compra": "kg",
    "costo_unitario": 30, "fecha_entrada": "2020-01-01T00:00:00", "fecha_recepcion": "2020-01-01"})
ok(r.status_code == 201, f"recepción con una fecha inventada en el cuerpo -> {r.status_code}")
lote = next(l for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"] if l["codigo_lote"] == "FR-021226")
guardada = datetime.strptime(lote["fecha_entrada"], "%Y-%m-%d %H:%M")
ok(abs((guardada - antes).total_seconds()) < 120, f"se guardó la fecha del sistema, no la enviada: {lote['fecha_entrada']}")

print("== recepcion.js")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 2], datos = JSON.parse(process.argv[process.argv.length - 1]);
const elementos = {}, handlers = {}, enviados = [], intervalos = [];
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", value: "", textContent: "", style: {}, required: false,
  placeholder: "", addEventListener(t, f) { handlers[id + ":" + t] = f; }, reset() {}, focus() {} };
let alCargar = null;
const ctx = { console, URLSearchParams, Date, Intl, setTimeout() {}, setInterval(f, ms) { intervalos.push(ms); },
  document: { addEventListener(t, f) { if (t === "DOMContentLoaded") alCargar = f; }, getElementById: el },
  window: { location: { search: "" } }, API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(),
  mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r, zonaNegocio: () => "America/Mexico_City",
  fetch: async (url, op) => {
    if (op && op.method === "POST") { enviados.push(JSON.parse(op.body));
      return { ok: true, status: 201, json: async () => ({ mensaje: "ok", cantidad_guardada: 1, unidad_base: "g", insumo: "x", codigo_lote: "X" }) }; }
    if (url.endsWith("/catalogos")) return { ok: true, status: 200, json: async () => datos.catalogos };
    return { ok: true, status: 200, json: async () => datos.lotes };
  } };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/recepcion.js", "utf8"), ctx);
(async () => {
  alCargar();
  await new Promise(r => setImmediate(r)); await new Promise(r => setImmediate(r));
  const fecha = el("rec-fecha-recepcion").textContent;
  Object.assign(el("rec-insumo"), { value: String(datos.catalogos.insumos[0].id_insumo) });
  Object.assign(el("rec-cantidad"), { value: "1" }); Object.assign(el("rec-costo"), { value: "10" });
  Object.assign(el("rec-lote"), { value: "AB-123" }); Object.assign(el("rec-unidad"), { value: "g" });
  await handlers["form-recepcion:submit"]({ preventDefault() {} });
  console.log(JSON.stringify({ fecha, intervalos, enviados, tabla: el("tabla-lotes-body").innerHTML }));
})();
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de recepcion.js)")
else:
    datos = {"catalogos": cat, "lotes": c.get("/api/almacen/lotes", headers=A).json()}
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ), json.dumps(datos)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        hoy = tiempo.ahora_local()
        ok(re.match(r"^\d{2}/\d{2}/\d{4},? \d{2}:\d{2}$", res["fecha"]) is not None and hoy.strftime("%d/%m/%Y") in res["fecha"],
           f"muestra la fecha y hora actuales del negocio: {res['fecha']!r}")
        ok(any(ms <= 60000 for ms in res["intervalos"]), f"se actualiza al menos cada minuto ({res['intervalos']})")
        ok(len(res["enviados"]) == 1, "al guardar se envía la entrada")
        ok(res["enviados"] and not any("fecha" in k.lower() for k in res["enviados"][0]),
           f"la fecha de recepción NO se manda al backend: {sorted(res['enviados'][0]) if res['enviados'] else []}")
        filas = res["tabla"].split("<tr")[1:]
        ok(filas and all(len(f.split("<td")) - 1 == 8 for f in filas), "cada fila de la tabla tiene 8 columnas")
        esperado = guardada.strftime("%d/%m/%Y %H:%M")
        ok(esperado in res["tabla"], f"la tabla muestra la fecha de recepción del lote nuevo ({esperado})")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

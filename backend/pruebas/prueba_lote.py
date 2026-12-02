"""
Prueba de CP-FUN-04 (RF 4): campo "Lote" en Recepción, separado del No. de factura/nota.

  - El lote es obligatorio, con formato (letras, números y guiones, 3 a 30) y único por insumo.
  - Se muestra en Recepción/Caducidades (lotes), Mermas, detalle de venta (consumo PEPS),
    Panel y reportes de consumo y mermas.
  - recepcion.js lo valida y lo envía; mermas.js lo muestra en el selector.

Uso (desde backend/):  python3 pruebas/prueba_lote.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_lote.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Insumo, LoteInsumo  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}

with SessionLocal() as db:
    ID_LECHE = db.scalar(select(Insumo.id_insumo).where(Insumo.nombre == "Leche entera"))
    ID_HARINA = db.scalar(select(Insumo.id_insumo).where(Insumo.nombre == "Harina de trigo"))
CAD = str(hoy_local() + timedelta(days=2))
_factura = iter(range(5000, 6000))


def recibir(lote, id_insumo=None, **extra):
    cuerpo = {"id_insumo": id_insumo or ID_LECHE, "cantidad_ingresada": 1, "unidad_compra": "L", "costo_unitario": 20,
              "caducidad": CAD, "numero_factura": f"FAC-{next(_factura)}", **extra}
    if lote is not ...:
        cuerpo["codigo_lote"] = lote
    return c.post("/api/almacen/recepcion", headers=K, json=cuerpo)


print("== Recepción: lote obligatorio y con formato (RF 4)")
r = recibir(...)
ok(r.status_code == 400 and r.json()["detail"] == "El lote es obligatorio (ej. LA-011126).", f"sin lote -> 400: {r.json().get('detail')}")
r = recibir("   ")
ok(r.status_code == 400 and "obligatorio" in r.json()["detail"], "lote en blanco -> 400")
for invalido in ("AB", "LA 011126", "LA_011126", "LOTE#1", "Ñ-123", "X" * 31):
    r = recibir(invalido)
    ok(r.status_code == 400 and "letras, números y guiones" in r.json().get("detail", ""), f"lote «{invalido}» -> 400")
ok(not any(t in r.json()["detail"] for t in ("Field", "required", "NULL", "SQL")), "mensaje en lenguaje de negocio")

r = recibir(" la-011126 ")
ok(r.status_code == 201 and r.json().get("codigo_lote") == "LA-011126", f"lote válido, en mayúsculas y sin espacios -> {r.status_code} {r.json().get('codigo_lote')}")
ID_LOTE = r.json().get("id_lote")

print("== Único por insumo")
r = recibir("LA-011126")
ok(r.status_code == 409 and r.json()["detail"] == "El lote LA-011126 ya está registrado para «Leche entera». Revisa el código del lote.",
   f"mismo lote, mismo insumo -> 409: {r.json().get('detail')}")
r = recibir("la-011126")
ok(r.status_code == 409, "también con minúsculas -> 409")
r = recibir("LA-011126", id_insumo=ID_HARINA, unidad_compra="kg")
ok(r.status_code == 201, f"mismo lote para OTRO insumo -> 201: {r.status_code}")
with SessionLocal() as db:
    try:
        db.add(LoteInsumo(id_insumo=ID_LECHE, codigo_lote="LA-011126", cantidad_recibida=1, cantidad_disponible=1, costo_unitario=1))
        db.commit()
        ok(False, "la base de datos rechaza un lote repetido para el mismo insumo")
    except Exception:
        db.rollback()
        ok(True, "la base de datos rechaza un lote repetido para el mismo insumo (índice único)")

print("== Nota de recepción (numero_factura) se conserva como campo propio (Diseño v2.1)")
lotes = {l["id_lote"]: l for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"]}
nuevo = lotes[ID_LOTE]
ok(nuevo["codigo_lote"] == "LA-011126" and nuevo["numero_factura"].startswith("FAC-"), f"lote {nuevo['codigo_lote']} y factura {nuevo['numero_factura']} por separado")
ok(all(l["codigo_lote"] for l in lotes.values()), "todos los lotes (también los del seed) tienen código")

print("== El lote se muestra en Mermas, venta, Panel y reportes")
r = c.post("/api/almacen/mermas", headers=A, json={"id_lote": ID_LOTE, "cantidad": 50, "motivo": "Derrame"})
ok(r.status_code == 200, f"merma sobre el lote nuevo -> {r.status_code}")
merma = c.get("/api/almacen/mermas", headers=A).json()["mermas"][0]
ok(merma["codigo_lote"] == "LA-011126", f"lista de mermas: lote {merma['codigo_lote']}")

prods = {p["nombre"]: p for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]}
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 50,
                                                 "detalles": [{"id_producto": prods["Latte"]["id_producto"], "cantidad": 1}]})
det = c.get(f"/api/ventas/{r.json()['id_venta']}", headers=A).json()
leche = next(i for i in det["insumos_consumidos"] if i["insumo"] == "Leche entera")
ok(leche["lotes"] and all(l["codigo_lote"] for l in leche["lotes"]) and sum(l["cantidad"] for l in leche["lotes"]) == leche["cantidad"],
   f"detalle de venta: consumo PEPS por lote {leche['lotes']}")

alertas = c.get("/api/dashboard/resumen", headers=A).json()["alertas"]
por_vencer = [a for a in alertas if a["id_lote"] == ID_LOTE]
ok(por_vencer and por_vencer[0]["lote"] == "LA-011126", f"Panel: alerta del lote por vencer muestra {por_vencer and por_vencer[0]['lote']}")

hoy = str(hoy_local())
co = c.get("/api/admin/reportes", headers=A, params={"tipo": "consumo", "fecha_inicio": hoy, "fecha_fin": hoy}).json()
ok(co["columnas"][-1] == "Lotes" and len(co["total"]) == len(co["columnas"]), "reporte de consumo con columna «Lotes»")
fila_leche = next(f for f in co["filas"] if f[0] == "Leche entera")
ok(all(l["codigo_lote"] in fila_leche[-1] for l in leche["lotes"]), f"consumo de leche por lotes: {fila_leche[-1]}")
me = c.get("/api/admin/reportes", headers=A, params={"tipo": "mermas", "fecha_inicio": hoy, "fecha_fin": hoy}).json()
ok(me["columnas"][-1] == "Lote" and any(f[-1] == "LA-011126" for f in me["filas"]), "reporte de mermas con columna «Lote»")
csv = c.get("/api/admin/reportes/exportar", headers=A, params={"tipo": "mermas", "formato": "csv", "fecha_inicio": hoy, "fecha_fin": hoy})
ok("LA-011126" in csv.content.decode("utf-8-sig"), "el CSV de mermas trae el lote")

# ---------------------------------------------------------------- frontend
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 1];
const elementos = {}, oyentes = {}, peticiones = [];
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", value: "", textContent: "", style: {}, required: false,
  addEventListener(t, f) { (oyentes[id + ":" + t] = oyentes[id + ":" + t] || []).push(f); }, reset() {}, focus() {} };
const ctx = { console, URLSearchParams, setTimeout() {}, setInterval() {}, zonaNegocio: () => "America/Mexico_City", peticiones, elementos,
  document: { addEventListener(t, f) { if (t === "DOMContentLoaded") ctx.alCargar = f; }, getElementById: el },
  window: { location: { search: "" } },
  fetch: async (u, o = {}) => { peticiones.push({ u, o }); return { ok: true, status: 201, json: async () => ({ insumos: [], proveedores: [], lotes: [], mermas: [], mensaje: "ok", codigo_lote: "X" }) }; },
  API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
  obtenerUsuario: () => ({ rol: "Cajero", id_usuario: 2 }), abrirModal() {}, cerrarModal() {}, mostrarConfirmacion() {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/recepcion.js", "utf8"), ctx);
(async () => {
  const res = {};
  ctx.alCargar();
  await new Promise(r => setImmediate(r));
  Object.assign(el("rec-insumo"), { value: "5" }); Object.assign(el("rec-cantidad"), { value: "1" });
  Object.assign(el("rec-unidad"), { value: "L" }); Object.assign(el("rec-costo"), { value: "20" }); Object.assign(el("rec-factura"), { value: " FAC-1045 " });
  const enviar = () => Promise.all(oyentes["form-recepcion:submit"].map(f => f({ preventDefault() {} })));
  el("rec-lote").value = "L 1";
  await enviar();
  res.postsInvalido = peticiones.filter(p => p.o.method === "POST").length;
  res.msgInvalido = el("alerta-recepcion").innerHTML;
  el("rec-lote").value = "la-011126";
  await enviar();
  const post = peticiones.find(p => p.o.method === "POST");
  res.cuerpo = post && JSON.parse(post.o.body);
  // mermas.js: texto del selector
  vm.runInContext(fs.readFileSync(raiz + "/frontend/js/mermas.js", "utf8").replace(/const API_ALMACEN[^\n]*\n/, ""), ctx);
  res.opcion = vm.runInContext(`textoLote({ insumo: "Leche entera", codigo_lote: "LA-011126", caducidad: "2026-12-12" })`, ctx);
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("== Node no está instalado: se omiten las pruebas del frontend")
else:
    print("== Frontend (Node): recepcion.js y mermas.js")
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["postsInvalido"] == 0 and "letras, números y guiones" in res["msgInvalido"], "recepcion.js no envía un lote con formato inválido")
        ok(res["cuerpo"] and res["cuerpo"]["codigo_lote"] == "LA-011126" and res["cuerpo"]["numero_factura"] == "FAC-1045",
           f"recepcion.js envía lote y factura por separado: {res['cuerpo']}")
        ok(res["opcion"] == "Leche entera · Lote LA-011126 · cad. 12/12/2026", f"selector de Mermas: «{res['opcion']}»")

estatico = (RAIZ / "frontend" / "recepcion.html").read_text(encoding="utf-8")
ok('id="rec-lote"' in estatico and "Lote *" in estatico and "Nota de recepción (opcional)" in estatico,
   "recepcion.html tiene «Lote *» y conserva la nota (numero_factura) como «Nota de recepción (opcional)»")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

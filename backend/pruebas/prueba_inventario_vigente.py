"""
Prueba de CP-FUN-08 (RF 8 / RF 10): el inventario refleja el descuento por venta y
Inventario (semáforo), Caducidades (lotes), Panel y Caja muestran la MISMA existencia
vigente por insumo después de cada movimiento.

Escenario del equipo evaluador: saldos iniciales de los 4 insumos del Panqué ->
vender 3 Panqués -> harina -150 g, mantequilla -60 g, azúcar -75 g, huevo -1.5 pza.
Luego recepción, merma, cancelación y lotes con estado inconsistente.

Uso (desde backend/):  python3 pruebas/prueba_inventario_vigente.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_inventario.db"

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

PANQUE = ("Harina de trigo", "Mantequilla", "Azúcar", "Huevo")
with SessionLocal() as db:
    IDS = {n: db.scalar(select(Insumo.id_insumo).where(Insumo.nombre == n)) for n in PANQUE}
    # Mínimo enorme: así el Panel muestra una alerta "Stock bajo" (con su existencia) para cada uno
    for n in PANQUE:
        db.get(Insumo, IDS[n]).minimo_reposicion = 10 ** 7
    db.commit()
NOMBRE = {v: k for k, v in IDS.items()}
ID_PANQUE = next(p["id_producto"] for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]
                 if p["nombre"] == "Panqué de mantequilla")


# ---------------------------------------------------------------- las 4 vistas
def vista_inventario():
    return {p["nombre"]: p["existencia_actual"] for p in c.get("/api/inventario/semaforo", headers=A).json()["productos"]
            if p["nombre"] in PANQUE}


def vista_caducidades():
    tot = {n: 0.0 for n in PANQUE}
    for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"]:
        if l["insumo"] in tot and l["estado"] == "Vigente":
            tot[l["insumo"]] += l["cantidad_disponible"]
    return {n: round(v, 2) for n, v in tot.items()}


def vista_panel():
    alertas = c.get("/api/dashboard/resumen", headers=A).json()["alertas"]
    res = {}
    for a in alertas:
        if a["accion"] == "Reabastecer" and a["insumo"] in PANQUE:
            res[a["insumo"]] = float(a["cantidad_restante"].split()[0].replace(",", ""))
    return res


def vista_caja():
    stock = c.get("/api/ventas/productos-disponibles", headers=K).json()["stock_insumos"]
    return {NOMBRE[int(i)]: v for i, v in stock.items() if int(i) in NOMBRE}


def coinciden(paso):
    inv, cad, pan, caja = vista_inventario(), vista_caducidades(), vista_panel(), vista_caja()
    ok(inv == cad == pan == caja,
       f"{paso}: Inventario = Caducidades = Panel = Caja -> {inv}" + ("" if inv == cad == pan == caja else f" | cad {cad} | panel {pan} | caja {caja}"))
    return inv


# ---------------------------------------------------------------- 1. venta (escenario del tester)
print("== Saldos iniciales")
inicial = coinciden("inicio")

print("== Vender 3 Panqués (RF 8)")
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 105,
                                                 "detalles": [{"id_producto": ID_PANQUE, "cantidad": 3}]})
ok(r.status_code == 201, f"cobro de 3 Panqués -> {r.status_code}")
ID_VENTA = r.json().get("id_venta")
despues = coinciden("tras la venta")
esperado = {"Harina de trigo": -150, "Mantequilla": -60, "Azúcar": -75, "Huevo": -1.5}
dif = {n: round(despues[n] - inicial[n], 2) for n in PANQUE}
ok(dif == esperado, f"semáforo descuenta harina -150 g, mantequilla -60 g, azúcar -75 g, huevo -1.5 pza -> {dif}")

print("== Decimales y código de insumo")
sem = {p["nombre"]: p for p in c.get("/api/inventario/semaforo", headers=A).json()["productos"]}
ok(sem["Huevo"]["existencia_actual"] == 28.5, f"huevo muestra 28.5 (no un entero redondeado) -> {sem['Huevo']['existencia_actual']}")
ok(all(re.fullmatch(r"INS-\d{3,}", p["codigo"]) for p in sem.values()), "el código del semáforo es el del insumo (INS-001), no una factura")
ok(sem["Huevo"]["codigo"] == f"INS-{IDS['Huevo']:03d}", f"código del huevo: {sem['Huevo']['codigo']}")
panel_huevo = next(a for a in c.get("/api/dashboard/resumen", headers=A).json()["alertas"] if a["insumo"] == "Huevo")
ok(panel_huevo["cantidad_restante"] == "28.5 pza", f"el Panel también muestra 28.5 pza -> {panel_huevo['cantidad_restante']}")

# ---------------------------------------------------------------- 2. otros movimientos
print("== Recepción (RF 4)")
cad = str(hoy_local() + timedelta(days=60))
r = c.post("/api/almacen/recepcion", headers=A, json={"id_insumo": IDS["Harina de trigo"], "cantidad_ingresada": 1, "unidad_compra": "kg",
                                                     "costo_unitario": 18, "caducidad": cad, "numero_factura": "FAC-9001",
                                                     "codigo_lote": "HT-9001"})
ok(r.status_code == 201, f"recepción de 1 kg de harina -> {r.status_code}")
tras = coinciden("tras la recepción")
ok(round(tras["Harina de trigo"] - despues["Harina de trigo"], 2) == 1000, "la harina sube 1000 g")

print("== Merma (RF 11)")
lote_mant = next(l for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"] if l["insumo"] == "Mantequilla" and l["estado"] == "Vigente")
r = c.post("/api/almacen/mermas", headers=A, json={"id_lote": lote_mant["id_lote"], "cantidad": 10, "motivo": "Derrame"})
ok(r.status_code == 200, f"merma de 10 g de mantequilla -> {r.status_code}")
tras_merma = coinciden("tras la merma")
ok(round(tras_merma["Mantequilla"] - tras["Mantequilla"], 2) == -10, "la mantequilla baja 10 g")

print("== Cancelación (RF 9)")
r = c.post(f"/api/ventas/{ID_VENTA}/cancelar", headers=A, json={"motivo": "Error de captura"})
ok(r.status_code == 200, f"cancelar la venta de 3 Panqués -> {r.status_code}")
tras_cancel = coinciden("tras la cancelación")
ok(tras_cancel["Huevo"] == inicial["Huevo"] and tras_cancel["Azúcar"] == inicial["Azúcar"], "huevo y azúcar regresan a su saldo inicial")

print("== Devolución parcial (RF 9)")
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 70,
                                                 "detalles": [{"id_producto": ID_PANQUE, "cantidad": 2}]})
ID_VENTA2 = r.json()["id_venta"]
tras_venta2 = coinciden("tras vender 2 Panqués")
id_det = c.get(f"/api/ventas/{ID_VENTA2}", headers=A).json()["detalles"][0]["id_detalle"]
r = c.post(f"/api/ventas/{ID_VENTA2}/devolver", headers=A,
           json={"motivo": "Devolución del cliente", "renglones": [{"id_detalle": id_det, "cantidad": 1}]})
ok(r.status_code == 200, f"devolver 1 de los 2 Panqués -> {r.status_code}")
tras_devolucion = coinciden("tras la devolución")
dif = {n: round(tras_devolucion[n] - tras_venta2[n], 2) for n in PANQUE}
ok(dif == {"Harina de trigo": 50, "Mantequilla": 20, "Azúcar": 25, "Huevo": 0.5},
   f"regresan los insumos de 1 Panqué en todas las vistas -> {dif}")
r = c.post(f"/api/ventas/{ID_VENTA2}/cancelar", headers=A, json={"motivo": "Error de captura"})
tras_cancel = coinciden("tras cancelar el resto")

print("== Lotes con estado inconsistente (antes: el semáforo los contaba y Caja no)")
with SessionLocal() as db:
    hoy = hoy_local()
    # Marcado Caducado (RF 6, bloqueado para ventas) aunque su fecha aún no llega
    db.add(LoteInsumo(id_insumo=IDS["Azúcar"], cantidad_recibida=5000, cantidad_disponible=5000, costo_unitario=26,
                      caducidad=hoy + timedelta(days=30), numero_factura="FAC-9002", codigo_lote="FAC-9002", estado="Caducado"))
    # Vencido por fecha pero todavía con estado Vigente (la sincronización lo pasa a Caducado)
    db.add(LoteInsumo(id_insumo=IDS["Harina de trigo"], cantidad_recibida=700, cantidad_disponible=700, costo_unitario=18,
                      caducidad=hoy - timedelta(days=1), numero_factura="FAC-9003", codigo_lote="FAC-9003", estado="Vigente"))
    db.commit()
final = coinciden("con lotes Caducado/vencidos")
ok(final["Azúcar"] == tras_cancel["Azúcar"] and final["Harina de trigo"] == tras_cancel["Harina de trigo"],
   "los lotes Caducado o vencidos no suman a la existencia vigente")
estados = {l["numero_factura"]: l["estado"] for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"]}
lotes_api = c.get("/api/almacen/lotes", headers=A).json()["lotes"]
ok(all(l["existencia_vigente_insumo"] == final[l["insumo"]] for l in lotes_api if l["insumo"] in PANQUE),
   "cada lote de Caducidades trae la existencia vigente de su insumo, igual que el Inventario")
ok(estados.get("FAC-9002") == "Caducado" and estados.get("FAC-9003") == "Caducado",
   f"Caducidades muestra ambos lotes como Caducado: {estados.get('FAC-9002')}, {estados.get('FAC-9003')}")

# ---------------------------------------------------------------- 3. semáforo en tiempo real (RF 10)
print("== semaforo.js se actualiza solo (RF 10: en tiempo real)")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 1];
const oyentes = {}, intervalos = [], peticiones = [];
const el = () => ({ textContent: "", innerHTML: "", value: "todas", classList: { add() {}, remove() {} } });
const ctx = { console, peticiones, intervalos, oyentes,
  setInterval: (f, ms) => { intervalos.push({ f, ms }); return intervalos.length; }, clearInterval() {}, setTimeout() {},
  document: { visibilityState: "visible", hidden: false,
              addEventListener: (t, f) => (oyentes["document:" + t] = oyentes["document:" + t] || []).push(f),
              getElementById: el, querySelectorAll: () => [] },
  window: { addEventListener: (t, f) => (oyentes["window:" + t] = oyentes["window:" + t] || []).push(f) },
  fetch: async (u) => { peticiones.push(u); return { ok: true, json: async () => ({ resumen: { verde: 0, amarillo: 0, rojo: 0 }, productos: [] }) }; },
  API_BASE: "", escaparHtml: t => String(t), abrirModal() {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/semaforo.js", "utf8"), ctx);
(async () => {
  for (const f of oyentes["document:DOMContentLoaded"] || []) await f();
  const res = { cargaInicial: peticiones.length, intervalos: intervalos.map(i => i.ms) };
  for (const f of oyentes["document:visibilitychange"] || []) await f();
  res.trasVolver = peticiones.length;
  for (const f of oyentes["window:focus"] || []) await f();
  res.trasFoco = peticiones.length;
  for (const i of intervalos) await i.f();
  res.trasIntervalo = peticiones.length;
  ctx.document.visibilityState = "hidden"; ctx.document.hidden = true;
  const antes = peticiones.length;
  for (const i of intervalos) await i.f();
  res.ocultaNoConsulta = peticiones.length === antes;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite)")
else:
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["cargaInicial"] == 1, "carga el inventario al abrir")
        ok(15000 in res["intervalos"], f"consulta periódica cada 15 s: {res['intervalos']}")
        ok(res["trasVolver"] > res["cargaInicial"], "recarga al volver a la pestaña (visibilitychange)")
        ok(res["trasFoco"] > res["trasVolver"], "recarga al recuperar el foco (focus)")
        ok(res["trasIntervalo"] > res["trasFoco"], "la consulta periódica recarga mientras la vista está abierta")
        ok(res["ocultaNoConsulta"], "con la pestaña oculta no consulta (consulta ligera)")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

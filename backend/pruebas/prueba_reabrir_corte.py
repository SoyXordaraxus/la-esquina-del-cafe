"""
Prueba de "Reabrir corte" (ajuste al bug exploratorio 11).

Con el corte del día cerrado, el cobro se bloquea. El Administrador puede reabrirlo desde
Ventas (sección Corte de caja):
  - POST /api/ventas/corte/reabrir: solo Administrador (Cajero -> 403); sin corte cerrado -> 409;
  - el cierre anterior se conserva como "reabierto" y queda en la bitácora (CORTE_REABIERTO);
  - Caja vuelve a cobrar; el siguiente cierre recalcula con TODAS las ventas del día;
  - se puede reabrir y cerrar más de una vez (reaperturas cuenta las veces);
  - ventas.html / historial_ventas.js: botón "Reabrir corte" solo para el Administrador y solo
    con el corte cerrado, con confirmación Sí/No antes de enviar;
  - caja.js detecta la reapertura sin recargar la página.

Uso (desde backend/):  python3 pruebas/prueba_reabrir_corte.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_reabrir_corte.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora, CorteCaja  # noqa: E402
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
prods = {p["nombre"]: p["id_producto"] for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]}


def cobrar(producto="Café americano"):     # americano $35, latte $50; en efectivo
    return c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 100,
                                                        "detalles": [{"id_producto": prods[producto], "cantidad": 1}]})


def corte():
    return c.get("/api/ventas/corte", headers=A).json()


def cerrar(fisico, cab=K):
    return c.post("/api/ventas/corte/cerrar", headers=cab, json={"efectivo_fisico": fisico})


def reabrir(cab=A, **cuerpo):
    return c.post("/api/ventas/corte/reabrir", headers=cab, json=cuerpo)


print("== Sin corte cerrado no hay nada que reabrir")
r = reabrir()
ok(r.status_code == 409 and "no está cerrado" in r.json()["detail"], f"-> 409: {r.json().get('detail')}")

print("== Se cobra, se cierra y el cobro queda bloqueado")
ok(cobrar().status_code == 201, "venta 1: Café americano $35")
ok(cerrar(35).status_code == 200 and corte()["cerrado"]["efectivo_esperado"] == 35, "corte cerrado con $35 esperados")
ok(cobrar().status_code == 409, "con el corte cerrado el cobro -> 409")

print("== Solo el Administrador reabre")
r = reabrir(K)
ok(r.status_code == 403, f"Cajero -> 403: {r.status_code}")
ok(corte()["cerrado"] is not None, "el corte sigue cerrado")
r = reabrir()
ok(r.status_code == 200 and r.json()["cerrado"] is None and r.json()["reaperturas"] == 1,
   f"Administrador -> 200; corte abierto, reaperturas 1: {r.json().get('reaperturas')}")
with SessionLocal() as db:
    filas = db.scalars(select(CorteCaja).where(CorteCaja.fecha_corte == hoy_local())).all()
    ok(len(filas) == 1 and filas[0].estado == "reabierto" and float(filas[0].efectivo_fisico) == 35,
       "el cierre anterior se conserva como «reabierto» con sus montos")
    bit = db.scalars(select(Bitacora).where(Bitacora.accion == "CORTE_REABIERTO")).all()
    ok(len(bit) == 1 and bit[0].id_usuario == 1 and "esperado $35.00" in bit[0].detalle, f"bitácora: «{bit and bit[0].detalle}»")
r = reabrir()
ok(r.status_code == 409, "reabrir otra vez sin cerrar -> 409")

print("== Caja vuelve a cobrar; el siguiente cierre recalcula con todas las ventas")
ok(c.get("/api/ventas/productos-disponibles", headers=K).json()["corte_cerrado"] is False, "productos-disponibles: corte_cerrado = false")
ok(cobrar("Latte").status_code == 201, "venta 2 después de reabrir: Latte $50")
ok(corte()["efectivo_esperado"] == 85, f"efectivo esperado recalculado: ${corte()['efectivo_esperado']} (35 + 50)")
r = cerrar(80)
ok(r.status_code == 200 and r.json()["cerrado"]["efectivo_esperado"] == 85 and r.json()["cerrado"]["diferencia"] == -5,
   "segundo cierre: esperado $85, contado $80, diferencia -$5")
ok(cobrar().status_code == 409, "y el cobro se vuelve a bloquear")

print("== Se puede reabrir más de una vez")
ok(reabrir().status_code == 200, "segunda reapertura -> 200")
ok(cerrar(85).status_code == 200 and corte()["reaperturas"] == 2 and corte()["cerrado"]["diferencia"] == 0,
   "tercer cierre cuadra; reaperturas = 2")
with SessionLocal() as db:
    estados = [f.estado for f in db.scalars(select(CorteCaja).where(CorteCaja.fecha_corte == hoy_local()).order_by(CorteCaja.id_corte))]
ok(estados == ["reabierto", "reabierto", "cerrado"], f"historial del día: {estados}")

# ---------------------------------------------------------------- frontend
cerrado_json, = [corte()]
abierto_json = dict(cerrado_json, cerrado=None)
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argCerrado, argAbierto, raiz] = process.argv.slice(-3);
function ventas(rol, respuestaCorte) {
  const elementos = {}, confirmaciones = [], peticiones = [];
  const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: "", style: {}, className: "",
    addEventListener() {} };
  const ctx = { console, setTimeout() {}, URLSearchParams, window: { location: { search: "" } },
    document: { addEventListener() {}, getElementById: el, querySelectorAll: () => [] },
    fetch: async (u, o = {}) => { peticiones.push({ url: u, metodo: o.method || "GET", cuerpo: o.body ? JSON.parse(o.body) : null });
      return { ok: true, status: 200, json: async () => respuestaCorte }; },
    API_BASE: "", escaparHtml: t => String(t), mensajeError: (d, r) => (d && d.detail) || r, mensajeExcepcion: (e, r) => r,
    obtenerUsuario: () => ({ rol, id_usuario: rol === "Administrador" ? 1 : 2 }), hoyNegocioISO: () => respuestaCorte.fecha,
    fechaHoraNegocio: t => t, mostrarToast() {}, abrirModal() {}, cerrarModal() {}, mostrarConfirmacion: o => confirmaciones.push(o) };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(raiz + "/frontend/js/historial_ventas.js", "utf8"), ctx);
  return { ctx, el, confirmaciones, peticiones };
}
(async () => {
  const res = {};
  const cerrado = JSON.parse(argCerrado), abierto = JSON.parse(argAbierto);
  // Administrador con el corte cerrado: botón visible, confirma y manda POST /corte/reabrir
  const a = ventas("Administrador", cerrado);
  await vm.runInContext(`cargarCorte("${cerrado.fecha}")`, a.ctx);
  res.adminCerrado = { boton: a.el("btn-reabrir-corte").style.display, nota: a.el("corte-reaperturas").textContent };
  vm.runInContext("pedirConfirmacionReabrir()", a.ctx);
  const conf = a.confirmaciones[0];
  res.confirmacion = conf && { titulo: conf.titulo, mensaje: conf.mensaje, boton: conf.textoConfirmar, irreversible: !!conf.irreversible };
  res.postAntes = a.peticiones.filter(p => p.metodo === "POST").length;
  await conf.onConfirmar();
  res.post = a.peticiones.find(p => p.metodo === "POST");
  // Cajero con el corte cerrado: sin botón; Administrador con el corte abierto: sin botón
  const k = ventas("Cajero", cerrado);
  await vm.runInContext(`cargarCorte("${cerrado.fecha}")`, k.ctx);
  res.cajero = k.el("btn-reabrir-corte").style.display;
  vm.runInContext("pedirConfirmacionReabrir()", k.ctx);
  res.cajeroConfirmaciones = k.confirmaciones.length;
  const ab = ventas("Administrador", abierto);
  await vm.runInContext(`cargarCorte("${abierto.fecha}")`, ab.ctx);
  res.adminAbierto = ab.el("btn-reabrir-corte").style.display;

  // caja.js: bloqueada por el corte; al reabrirse, revisarReapertura() habilita el cobro
  let catalogo = { productos: [], categorias: [], corte_cerrado: true, aviso_corte: "El corte de hoy ya se cerró." };
  const ce = {};
  const nuevo = id => ({ id, innerHTML: "", textContent: "", value: "", style: {}, disabled: false, dataset: {}, hijos: [],
    classList: { add() {}, remove() {} }, addEventListener() {}, appendChild(h) { this.hijos.push(h); }, setAttribute() {} });
  const cel = id => ce[id] = ce[id] || nuevo(id);
  const cctx = { console, setTimeout() {}, clearTimeout() {}, URLSearchParams, window: { location: { search: "" } },
    document: { addEventListener(t, f) { if (t === "DOMContentLoaded") cctx.alCargar = f; }, getElementById: cel, visibilityState: "visible",
                createElement: () => nuevo(""), querySelectorAll: () => [], querySelector: () => null },
    fetch: async () => ({ ok: true, status: 200, json: async () => catalogo }),
    API_BASE: "", escaparHtml: t => String(t), mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
    abrirModal() {}, cerrarModal() {}, mostrarConfirmacion() {}, mostrarToast() {} };
  vm.createContext(cctx);
  vm.runInContext(fs.readFileSync(raiz + "/frontend/js/caja.js", "utf8"), cctx);
  cctx.alCargar();
  await new Promise(r => setTimeout(r, 20));
  res.cajaAntes = cel("btn-abrir-cobro").disabled;
  catalogo = { productos: [], categorias: [], corte_cerrado: false, aviso_corte: null };
  vm.runInContext("revisarReapertura()", cctx);
  await new Promise(r => setTimeout(r, 20));
  res.cajaDespues = { deshabilitado: cel("btn-abrir-cobro").disabled, aviso: cel("aviso-corte").style.display };
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("== Node no está instalado: se omite la parte del frontend")
else:
    print("== Frontend (Node): historial_ventas.js y caja.js")
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(cerrado_json), json.dumps(abierto_json), str(RAIZ)],
                            capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["adminCerrado"]["boton"] == "" and "se reabrió 2 veces" in res["adminCerrado"]["nota"],
           f"Administrador, corte cerrado: «Reabrir corte» visible y nota «{res['adminCerrado']['nota']}»")
        cf = res["confirmacion"]
        ok(cf and cf["titulo"] == "Reabrir corte de caja" and cf["boton"] == "Sí, reabrir corte" and "volver a cobrar" in cf["mensaje"]
           and not cf["irreversible"], f"confirmación Sí/No (no irreversible): {cf}")
        ok(res["postAntes"] == 0, "no se envía nada antes de confirmar")
        ok(res["post"] and res["post"]["url"].endswith("/api/ventas/corte/reabrir") and res["post"]["cuerpo"] == {"fecha": cerrado_json["fecha"]},
           f"al confirmar: POST {res['post'] and res['post']['url']} {res['post'] and res['post']['cuerpo']}")
        ok(res["cajero"] == "none" and res["cajeroConfirmaciones"] == 0, "Cajero: sin botón y sin diálogo")
        ok(res["adminAbierto"] == "none", "corte abierto: sin botón")
        ok(res["cajaAntes"] is True and res["cajaDespues"] == {"deshabilitado": False, "aviso": "none"},
           "caja.js: tras la reapertura, revisarReapertura() habilita «Cobrar» sin recargar la página")
html = (RAIZ / "frontend" / "ventas.html").read_text(encoding="utf-8")
ok('id="btn-reabrir-corte"' in html and ">Reabrir corte<" in html, "ventas.html tiene el botón «Reabrir corte» en la sección Corte de caja")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

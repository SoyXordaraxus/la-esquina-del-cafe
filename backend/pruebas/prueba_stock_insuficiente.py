"""
Prueba de CP-FUN-07 / CP-FUN-19 (RF 7): con inventario insuficiente el cobro se detiene,
no se descuentan insumos y la comanda se conserva intacta.

En pantalla los productos sin stock se bloquean ANTES de agregarlos (RF 7.1), por eso el
equipo evaluador no pudo llegar al cobro. Esta prueba manda la comanda directo al API:
  - Capuchino + Latte con 300 ml de leche (se necesitan 350) -> 409 con mensaje de negocio,
    sin venta, sin cambios en lotes, sin detalle_consumo_peps ni movimientos.
  - Concurrencia: varios cobros simultáneos que juntos exceden el stock -> solo pasan los
    que caben, el resto recibe 409 y los saldos nunca quedan negativos ni se vende de más.
  - caja.js ante un 409: conserva la comanda, muestra qué falta y ofrece "Ajustar comanda".

Uso (desde backend/):  python3 pruebas/prueba_stock_insuficiente.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía; con una base
MySQL vacía prueba el bloqueo SELECT ... FOR UPDATE).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_stock.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select, update  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal, engine  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora, DetalleConsumoPeps, DetalleVenta, Insumo, LoteInsumo, MovimientoInventario, Venta  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
print(f"Motor: {engine.dialect.name}")
c = TestClient(app)
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
PROD = {p["nombre"]: p["id_producto"] for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]}
with SessionLocal() as db:
    ID_LECHE = db.scalar(select(Insumo.id_insumo).where(Insumo.nombre == "Leche entera"))
    ID_LOTE = db.scalars(select(LoteInsumo.id_lote).where(LoteInsumo.id_insumo == ID_LECHE)
                         .order_by(LoteInsumo.caducidad.desc())).first()   # el lote vigente más lejano


def dejar_leche(ml):
    """Solo un lote vigente de leche con 'ml' mililitros."""
    with SessionLocal() as db:
        db.execute(update(LoteInsumo).where(LoteInsumo.id_insumo == ID_LECHE, LoteInsumo.id_lote != ID_LOTE)
                   .values(cantidad_disponible=0, estado="Agotado"))
        db.execute(update(LoteInsumo).where(LoteInsumo.id_lote == ID_LOTE).values(cantidad_disponible=ml, estado="Vigente"))
        db.commit()


def foto():
    with SessionLocal() as db:
        return {
            "lotes": {l.id_lote: (float(l.cantidad_disponible), l.estado) for l in db.scalars(select(LoteInsumo))},
            "ventas": db.scalar(select(func.count(Venta.id_venta))),
            "detalles": db.scalar(select(func.count(DetalleVenta.id_detalle))),
            "peps": db.scalar(select(func.count(DetalleConsumoPeps.id_consumo))),
            "movs": db.scalar(select(func.count(MovimientoInventario.id_movimiento))),
            "bitacora_ventas": db.scalar(select(func.count(Bitacora.id_bitacora)).where(Bitacora.accion == "VENTA_REGISTRADA")),
        }


def leche():
    with SessionLocal() as db:
        return float(db.get(LoteInsumo, ID_LOTE).cantidad_disponible)


print("== Capuchino + Latte con 300 ml de leche (se necesitan 150 + 200 = 350 ml)")
dejar_leche(300)
antes = foto()
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 100,
                                                 "detalles": [{"id_producto": PROD["Capuchino"], "cantidad": 1},
                                                              {"id_producto": PROD["Latte"], "cantidad": 1}]})
ok(r.status_code == 409, f"POST /api/ventas/cobrar -> {r.status_code}")
cuerpo = r.json()
ok(cuerpo["detail"] == "Inventario insuficiente. No se realizó el cobro.", f"mensaje de negocio: «{cuerpo['detail']}»")
ok(not any(t in json.dumps(cuerpo, ensure_ascii=False) for t in ("SQL", "NULL", "Exception", "Traceback")), "sin términos técnicos")
falta = cuerpo.get("faltantes") or []
ok(len(falta) == 1 and falta[0]["insumo"] == "Leche entera" and falta[0]["necesario"] == 350 and falta[0]["disponible"] == 300,
   f"indica qué falta: {falta}")
despues = foto()
ok(despues["ventas"] == antes["ventas"] and despues["detalles"] == antes["detalles"], "no se creó la venta ni sus renglones")
ok(despues["lotes"] == antes["lotes"], "ningún lote cambió (ni leche ni café)")
ok(despues["peps"] == antes["peps"] and despues["movs"] == antes["movs"], "no se escribió en detalle_consumo_peps ni en movimientos")
ok(despues["bitacora_ventas"] == antes["bitacora_ventas"], "no se registró ninguna venta en la bitácora")

print("== «Ajustar comanda»: el backend calcula la comanda ajustada (validar-comanda)")
r = c.post("/api/ventas/validar-comanda", headers=K, json={"detalles": [{"id_producto": PROD["Capuchino"], "cantidad": 1},
                                                                        {"id_producto": PROD["Latte"], "cantidad": 1}]})
v = r.json()
ok(r.status_code == 200 and not v["comanda_valida"] and v["ajustada"] == [{"id_producto": PROD["Capuchino"], "cantidad": 1}]
   and v["cambios"] == [{"id_producto": PROD["Latte"], "nombre": "Latte", "antes": 1, "despues": 0}],
   f"con 300 ml cabe el capuchino y el latte se quita: {v['ajustada']} {v['cambios']}")
ok(foto()["lotes"] == despues["lotes"], "validar la comanda no cambia ningún lote")

print("== Concurrencia: cobros simultáneos que juntos exceden el stock")
for ronda, (ml, hilos, esperados) in enumerate(((300, 2, 1), (300, 4, 1), (700, 6, 3)), start=1):
    dejar_leche(ml)
    ventas_antes = foto()["ventas"]
    resultados = []
    barrera = threading.Barrier(hilos)

    def cobrar_latte():
        cliente = TestClient(app)
        barrera.wait()
        resp = cliente.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Tarjeta externa",
                                                                  "detalles": [{"id_producto": PROD["Latte"], "cantidad": 1}]})
        resultados.append(resp.status_code)

    ts = [threading.Thread(target=cobrar_latte) for _ in range(hilos)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    saldo = leche()
    ok(sorted(resultados) == [201] * esperados + [409] * (hilos - esperados),
       f"ronda {ronda}: {hilos} lattes con {ml} ml -> pasan {esperados}, el resto 409: {sorted(resultados)}")
    ok(saldo == ml - 200 * esperados and saldo >= 0, f"ronda {ronda}: saldo final {saldo} ml (nunca negativo ni vendido de más)")
    ok(foto()["ventas"] - ventas_antes == esperados, f"ronda {ronda}: se registraron exactamente {esperados} venta(s)")

# ---------------------------------------------------------------- caja.js ante un 409
CATALOGO = {
    "productos": [
        {"id_producto": 2, "nombre": "Capuchino", "categoria": "Bebidas calientes", "precio": 45, "disponible": True, "max_porciones": 13,
         "receta": [{"id_insumo": 1, "cantidad": 18}, {"id_insumo": 2, "cantidad": 150}]},
        {"id_producto": 3, "nombre": "Latte", "categoria": "Bebidas calientes", "precio": 50, "disponible": True, "max_porciones": 10,
         "receta": [{"id_insumo": 1, "cantidad": 18}, {"id_insumo": 2, "cantidad": 200}]},
    ],
    "stock_insumos": {"1": 5000, "2": 2000},
}
CATALOGO_TRAS = json.loads(json.dumps(CATALOGO))
CATALOGO_TRAS["stock_insumos"]["2"] = 300   # otro cajero vendió: solo quedan 300 ml
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argDatos, raiz] = process.argv.slice(-2);
const datos = JSON.parse(argDatos);
const { validarDoble } = require(raiz + "/backend/pruebas/datos/doble_validar_comanda.js");
function crearEl(id) {
  return { id, _html: "", get innerHTML() { return this._html; }, set innerHTML(v) { this._html = v; this.children = []; },
    textContent: "", value: "", style: {}, disabled: false, children: [], dataset: {}, oyentes: {},
    addEventListener(t, f) { (this.oyentes[t] = this.oyentes[t] || []).push(f); }, appendChild(h) { this.children.push(h); } };
}
const elementos = {};
const el = id => elementos[id] = elementos[id] || crearEl(id);
const ctx = { console, Intl, Date, URLSearchParams, setTimeout() {}, setInterval() {}, toasts: [], alertas: [],
  Headers: class { constructor(h) { this.h = Object.assign({}, h); } has(k) { return k in this.h; } set(k, v) { this.h[k] = v; } },
  localStorage: { getItem: () => JSON.stringify({ id_usuario: 2, token: "t", rol: "Cajero" }), setItem() {}, removeItem() {} },
  alert: m => ctx.alertas.push(m),
  document: { addEventListener() {}, getElementById: el, querySelectorAll: () => [], querySelector: () => ({ checked: true, value: "Efectivo" }),
              createElement: () => crearEl("nuevo") } };
let catalogo = datos.catalogo;
ctx.window = { location: { protocol: "http:", hostname: "127.0.0.1", port: "8000", origin: "http://127.0.0.1:8000", pathname: "/caja.html", search: "", replace() {} },
  fetch: async (u, o = {}) => {
    if (u.endsWith("/validar-comanda")) return { ok: true, status: 200, json: async () => validarDoble(catalogo, JSON.parse(o.body)) };
    if ((o.method || "GET") === "POST") { catalogo = datos.tras; return { ok: false, status: 409, json: async () => datos.respuesta409 }; }
    return { ok: true, status: 200, json: async () => catalogo };
  }, addEventListener() {} };
ctx.window.window = ctx.window; ctx.location = ctx.window.location;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/config.js", "utf8"), ctx);
vm.runInContext(`this.fetch = window.fetch; function escaparHtml(t) { return String(t); }
  function abrirModal() {} function cerrarModal() {} function mostrarToast(texto, tipo) { toasts.push({ texto, tipo }); }
  function idUsuarioActual() { return 2; } function obtenerUsuario() { return { id_usuario: 2 }; }`, ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/caja.js", "utf8"), ctx);
(async () => {
  await vm.runInContext("cargarProductos()", ctx);
  vm.runInContext("configurarEventos()", ctx);
  await vm.runInContext("agregarAComanda(buscarProducto(2)); agregarAComanda(buscarProducto(3));", ctx);
  const res = { antes: vm.runInContext("JSON.stringify(comanda)", ctx) };
  await vm.runInContext("procesarVenta({ formaPago: 'Efectivo', monto: 100 })", ctx);
  res.despues = vm.runInContext("JSON.stringify(comanda)", ctx);
  res.alerta = { display: el("alerta-stock").style.display, texto: el("alerta-stock").textContent };
  res.boton = el("btn-ajustar-comanda").style.display;
  for (const f of el("btn-ajustar-comanda").oyentes.click || []) await f();
  res.ajustada = vm.runInContext("JSON.stringify(comanda.map(i => [i.nombre, i.cantidad]))", ctx);
  res.botonTras = el("btn-ajustar-comanda").style.display;
  res.toast = ctx.toasts.slice(-1)[0];
  res.alertas = ctx.alertas;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
NODE = shutil.which("node")
if not NODE:
    print("== Node no está instalado: se omiten las pruebas de caja.js")
else:
    print("== caja.js ante un 409 (Node)")
    datos = {"catalogo": CATALOGO, "tras": CATALOGO_TRAS, "respuesta409": cuerpo}
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(datos), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1500:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["despues"] == res["antes"], "la comanda se conserva intacta tras el 409")
        ok(res["alerta"]["display"] == "block" and "Inventario insuficiente" in res["alerta"]["texto"] and "Leche entera" in res["alerta"]["texto"],
           f"muestra el mensaje y qué falta: «{res['alerta']['texto']}»")
        ok(res["boton"] == "block", "aparece el botón «Ajustar comanda»")
        ok(res["ajustada"] == json.dumps([["Capuchino", 1]], separators=(",", ":")),
           f"«Ajustar comanda» reduce a lo disponible (300 ml: cabe el capuchino, el latte se quita): {res['ajustada']}")
        ok(res["botonTras"] == "none" and res["toast"] and "Latte" in res["toast"]["texto"], f"avisa el ajuste: {res['toast']}")
        ok(res["alertas"] == [], "sin alert()")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

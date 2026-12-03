"""
Prueba de CP-FUN-18 (RF 9): devolución de productos específicos, corte de caja y
tarjetas resumen del historial.

  1. Venta de 1 Café americano + 1 Panqué -> devolver solo el Panqué: se restituyen sus
     insumos al mismo lote, el café sigue descontado, el neto baja $35.00, el estado es
     devolucion_parcial y se refleja en el reporte de ventas netas, el resumen y el corte.
  2. Devolución con el lote ya caducado: esa parte va a merma automática (Caducidad).
  3. Devoluciones por unidades (proporcionales y exactas), devolución total, una venta con
     devolución no se cancela (se devuelve el resto), cancelación de una venta Finalizada,
     validaciones y permisos.
  4. Corte de caja: efectivo esperado = ventas en efectivo - cancelaciones - devoluciones;
     cierre con el efectivo contado, diferencia, responsable, bitácora y un corte por día.

Uso (desde backend/):  python3 pruebas/prueba_devolucion_parcial.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_devolucion.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora, CorteCaja, Insumo, LoteInsumo, Merma, MovimientoInventario  # noqa: E402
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
PROD = {p["nombre"]: p["id_producto"] for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]}
with SessionLocal() as db:
    INS = {i.nombre: i.id_insumo for i in db.scalars(select(Insumo))}


def saldos():
    """Saldo por lote de los insumos del café y del panqué."""
    with SessionLocal() as db:
        return {(l.id_insumo, l.id_lote): float(l.cantidad_disponible) for l in db.scalars(select(LoteInsumo))}


def por_insumo(s, nombre):
    return round(sum(v for (i, _l), v in s.items() if i == INS[nombre]), 4)


def cobrar(detalles, forma="Efectivo", monto=None):
    cuerpo = {"forma_pago": forma, "detalles": [{"id_producto": PROD[n], "cantidad": q} for n, q in detalles]}
    if monto is not None:
        cuerpo["monto_recibido"] = monto
    r = c.post("/api/ventas/cobrar", headers=K, json=cuerpo)
    assert r.status_code == 201, r.text
    return r.json()["id_venta"]


def detalle(id_venta):
    return c.get(f"/api/ventas/{id_venta}", headers=A).json()


def renglon(venta, nombre):
    return next(d for d in venta["detalles"] if d["nombre"] == nombre)


def devolver(id_venta, renglones, motivo="Devolución del cliente", headers=A):
    return c.post(f"/api/ventas/{id_venta}/devolver", headers=headers, json={"motivo": motivo, "renglones": renglones})


def reporte_ventas():
    return c.get("/api/admin/reportes", headers=A, params={"tipo": "ventas", "fecha_inicio": HOY, "fecha_fin": HOY}).json()["resumen"]


# ---------------------------------------------------------------- 1. caso del tester
print("== 1. Café americano + Panqué -> devolver solo el Panqué")
antes_venta = saldos()
V1 = cobrar([("Café americano", 1), ("Panqué de mantequilla", 1)], monto=70)
tras_venta = saldos()
rep_antes = reporte_ventas()
corte_antes = c.get("/api/ventas/corte", headers=A).json()
res_antes = c.get("/api/ventas/resumen", headers=A, params={"fecha": HOY}).json()
v = detalle(V1)
panque = renglon(v, "Panqué de mantequilla")

r = devolver(V1, [{"id_detalle": panque["id_detalle"], "cantidad": 1}])
ok(r.status_code == 200, f"POST /devolver -> {r.status_code} {r.json().get('detail', '')}")
v = r.json()
ok(v["estado"] == "devolucion_parcial", f"estado devolucion_parcial -> {v['estado']}")
ok(v["total"] == 70 and v["total_devuelto"] == 35 and v["total_neto"] == 35, f"total $70, devuelto $35, neto $35 -> {v['total']}/{v['total_devuelto']}/{v['total_neto']}")
ok(renglon(v, "Panqué de mantequilla")["cantidad_devuelta"] == 1 and renglon(v, "Café americano")["cantidad_devuelta"] == 0,
   "el detalle muestra lo ya devuelto por renglón")
tras_dev = saldos()
for nombre, cant in (("Harina de trigo", 50), ("Mantequilla", 20), ("Azúcar", 25), ("Huevo", 0.5)):
    ok(por_insumo(tras_dev, nombre) == por_insumo(antes_venta, nombre), f"{nombre}: regresan {cant} (vuelve al saldo previo a la venta)")
ok(all(tras_dev[k] == antes_venta[k] for k in antes_venta if k[0] in (INS["Harina de trigo"], INS["Huevo"])),
   "se restituye al MISMO lote del que salió")
ok(por_insumo(tras_dev, "Café molido") == por_insumo(antes_venta, "Café molido") - 18, "el café del americano sigue descontado (-18 g)")
ok(v["restituidos"] and not v["enviados_a_merma"], f"{len(v['restituidos'])} lote(s) restituido(s), ninguno a merma")

rep = reporte_ventas()
ok(round(rep["netas"] - rep_antes["netas"], 2) == -35 and rep["brutas"] == rep_antes["brutas"],
   f"reporte de ventas netas: -$35.00 (brutas igual) -> {rep_antes['netas']} -> {rep['netas']}")
ok(rep["completadas"] == rep_antes["completadas"], "la venta sigue contando como completada (parcial)")
res = c.get("/api/ventas/resumen", headers=A, params={"fecha": HOY}).json()
ok(round(res["netas"] - res_antes["netas"], 2) == -35 and round(res["cancelaciones_devoluciones"] - res_antes["cancelaciones_devoluciones"], 2) == 35,
   f"tarjetas del historial: devoluciones +$35, netas -$35 -> {res}")
corte = c.get("/api/ventas/corte", headers=A).json()
ok(round(corte["efectivo_esperado"] - corte_antes["efectivo_esperado"], 2) == -35 and corte["devoluciones_efectivo"] == 35,
   f"corte: efectivo esperado -$35.00 -> {corte_antes['efectivo_esperado']} -> {corte['efectivo_esperado']}")
with SessionLocal() as db:
    movs = db.scalars(select(MovimientoInventario).where(MovimientoInventario.id_venta == V1,
                                                        MovimientoInventario.tipo_movimiento == "ENTRADA_DEVOLUCION")).all()
    bit = db.scalars(select(Bitacora).where(Bitacora.accion == "VENTA_DEVOLUCION")).all()
ok(len(movs) == 4, f"4 movimientos ENTRADA_DEVOLUCION (uno por insumo del panqué) -> {len(movs)}")
ok(bit and "Venta #%d" % V1 in bit[-1].detalle and "$35.00" in bit[-1].detalle, f"bitácora: {bit[-1].detalle if bit else '-'}")
co = c.get("/api/admin/reportes", headers=A, params={"tipo": "consumo", "fecha_inicio": HOY, "fecha_fin": HOY}).json()
nombres = {f[0]: f[2] for f in co["filas"]}
ok(nombres.get("Café molido") == "18" and "Harina de trigo" not in nombres, f"reporte de consumo neto: café 18 g y nada del panqué -> {nombres}")

print("== Validaciones y permisos")
americano = renglon(v, "Café americano")
r = devolver(V1, [{"id_detalle": panque["id_detalle"], "cantidad": 1}])
ok(r.status_code == 400 and "solo quedan 0" in r.json()["detail"], f"devolver más de lo vendido -> 400: {r.json().get('detail')}")
r = devolver(V1, [{"id_detalle": americano["id_detalle"], "cantidad": 1}], motivo="Porque sí")
ok(r.status_code == 400 and "Motivo" in r.json()["detail"], "motivo fuera del catálogo -> 400")
r = devolver(V1, [{"id_detalle": americano["id_detalle"], "cantidad": 1}], headers=K)
ok(r.status_code == 403, f"Cajero -> 403 ({r.status_code})")
V_otra = cobrar([("Café americano", 1)], monto=35)
r = devolver(V1, [{"id_detalle": renglon(detalle(V_otra), "Café americano")["id_detalle"], "cantidad": 1}])
ok(r.status_code == 400 and "no pertenece" in r.json()["detail"], "renglón de otra venta -> 400")
ok(devolver(999999, [{"id_detalle": 1, "cantidad": 1}]).status_code == 404, "venta inexistente -> 404")

print("== Devolver el resto -> 'devuelta'")
r = devolver(V1, [{"id_detalle": americano["id_detalle"], "cantidad": 1}])
ok(r.status_code == 200 and r.json()["estado"] == "devuelta" and r.json()["total_neto"] == 0, f"estado devuelta, neto $0 -> {r.json().get('estado')}")
ok(por_insumo(saldos(), "Café molido") == por_insumo(antes_venta, "Café molido") - 18, "el café también regresó (la venta se devolvió completa)")
r = devolver(V1, [{"id_detalle": americano["id_detalle"], "cantidad": 1}])
ok(r.status_code == 409, f"otra devolución sobre una venta devuelta -> 409 ({r.status_code})")
r = c.post(f"/api/ventas/{V1}/cancelar", headers=A, json={"motivo": "Error de captura"})
ok(r.status_code == 409, f"cancelar una venta ya devuelta -> 409 ({r.status_code})")
ok(reporte_ventas()["completadas"] == rep_antes["completadas"], "la venta devuelta ya no cuenta como completada (solo la nueva de la validación)")

# ---------------------------------------------------------------- 3. unidades y cancelación
print("== 3. Devolución por unidades: proporcional y exacta")
inicial = saldos()
V3 = cobrar([("Panqué de mantequilla", 3)], monto=105)
p3 = renglon(detalle(V3), "Panqué de mantequilla")
ok(devolver(V3, [{"id_detalle": p3["id_detalle"], "cantidad": 1}]).status_code == 200, "devolver 1 de 3 panqués")
s = saldos()
ok(round(por_insumo(s, "Huevo") - por_insumo(inicial, "Huevo"), 4) == -1.0, "huevo: se vendieron 1.5 y regresó 0.5 (proporcional)")
r = devolver(V3, [{"id_detalle": p3["id_detalle"], "cantidad": 2}])
ok(r.status_code == 200 and r.json()["estado"] == "devuelta", "devolver los otros 2 -> devuelta")
ok(saldos() == inicial, "al devolver todo, cada lote queda exactamente como antes de la venta")

print("== Con devolución no se cancela; el resto se devuelve con «Devolver» (SRS v1.3 RF 9, CP-FUN-09)")
inicial = saldos()
V4 = cobrar([("Capuchino", 2)], monto=90)
c4 = renglon(detalle(V4), "Capuchino")
ok(devolver(V4, [{"id_detalle": c4["id_detalle"], "cantidad": 1}]).status_code == 200, "devolver 1 de 2 capuchinos")
antes_cancelar = saldos()
r = c.post(f"/api/ventas/{V4}/cancelar", headers=A, json={"motivo": "Error de captura"})
ok(r.status_code == 409 and r.json()["detail"] == f"La venta #{V4} ya tiene devoluciones; para regresar el resto usa «Devolver».",
   f"cancelar una venta con devolución -> 409: {r.status_code} {r.json().get('detail')}")
ok(detalle(V4)["estado"] == "devolucion_parcial" and saldos() == antes_cancelar, "la venta y el inventario no cambian al rechazar la cancelación")
r = devolver(V4, [{"id_detalle": c4["id_detalle"], "cantidad": 1}])
ok(r.status_code == 200 and r.json()["estado"] == "devuelta", f"devolver el capuchino restante -> devuelta ({r.status_code})")
ok(saldos() == inicial, "leche y café quedan como antes: no se restituye dos veces lo ya devuelto")
v4 = detalle(V4)
ok(v4["estado"] == "devuelta" and v4["total_neto"] == 0, "la venta queda devuelta y con neto $0")

print("== Cancelar una venta Finalizada sigue funcionando")
inicial = saldos()
V5 = cobrar([("Capuchino", 1)], monto=45)
r = c.post(f"/api/ventas/{V5}/cancelar", headers=A, json={"motivo": "Error de captura"})
ok(r.status_code == 200 and r.json()["estado"] == "cancelada", f"cancelar una venta completada -> {r.status_code}")
ok(saldos() == inicial, "el inventario vuelve a como estaba antes de la venta")
ok(detalle(V5)["estado"] == "cancelada", "la venta queda cancelada")

# ---------------------------------------------------------------- 2. lote caducado
print("== 2. Devolución con el lote ya caducado -> merma automática")
V2 = cobrar([("Panqué de mantequilla", 1)], monto=35)
d2 = detalle(V2)
lote_mant = next(l for i in d2["insumos_consumidos"] if i["insumo"] == "Mantequilla" for l in i["lotes"])
with SessionLocal() as db:
    lote = db.get(LoteInsumo, lote_mant["id_lote"])
    lote.caducidad = hoy_local() - timedelta(days=1)   # venció después de la venta
    db.commit()
    saldo_mant = float(lote.cantidad_disponible)
    mermas_antes = len(db.scalars(select(Merma)).all())
r = devolver(V2, [{"id_detalle": renglon(d2, "Panqué de mantequilla")["id_detalle"], "cantidad": 1}], motivo="Producto en mal estado")
ok(r.status_code == 200, f"devolución -> {r.status_code}")
res2 = r.json()
ok(len(res2["enviados_a_merma"]) == 1 and res2["enviados_a_merma"][0]["codigo_lote"] == lote_mant["codigo_lote"]
   and res2["enviados_a_merma"][0]["cantidad"] == 20, f"la mantequilla (20 g, lote caducado) va a merma: {res2['enviados_a_merma']}")
ok(len(res2["restituidos"]) == 3, "harina, azúcar y huevo sí regresan a sus lotes")
with SessionLocal() as db:
    nuevas = db.scalars(select(Merma).order_by(Merma.id_merma.desc())).all()[: len(db.scalars(select(Merma)).all()) - mermas_antes]
    ok(len(nuevas) == 1 and nuevas[0].motivo == "Caducidad" and float(nuevas[0].cantidad) == 20, "merma registrada con motivo «Caducidad»")
    ok(float(db.get(LoteInsumo, lote_mant["id_lote"]).cantidad_disponible) == saldo_mant, "el lote caducado no recupera saldo")

# ---------------------------------------------------------------- 4. corte de caja
print("== 4. Corte de caja")
V_tarjeta = cobrar([("Latte", 1)], forma="Tarjeta externa")
corte = c.get("/api/ventas/corte", headers=A, params={"fecha": HOY}).json()
historial = c.get("/api/ventas/historial", headers=A, params={"fecha": HOY}).json()
efectivo = [h for h in historial if h["forma_pago"] == "Efectivo"]
esperado = round(sum(h["total_neto"] for h in efectivo), 2)
ok(corte["ventas_efectivo"] == round(sum(h["total"] for h in efectivo), 2), f"ventas en efectivo del día: ${corte['ventas_efectivo']}")
ok(corte["efectivo_esperado"] == esperado
   and round(corte["ventas_efectivo"] - corte["cancelaciones_efectivo"] - corte["devoluciones_efectivo"], 2) == esperado,
   f"esperado = ventas - cancelaciones - devoluciones = ${esperado} -> ${corte['efectivo_esperado']}")
ok(corte["ventas_tarjeta_netas"] == 50, "las ventas con tarjeta no entran al efectivo (se informan aparte)")
ok(corte["cerrado"] is None, "el corte del día aún no está cerrado")
r = c.get("/api/ventas/corte", headers=K, params={"fecha": HOY})
ok(r.status_code == 200 and r.json()["efectivo_esperado"] == esperado, f"el Cajero consulta el efectivo esperado del día -> {r.status_code}")
r = c.post("/api/ventas/corte/cerrar", headers=K, json={"efectivo_fisico": esperado - 5})
ok(r.status_code == 200, f"el Barista/Cajero cierra el corte (CP-FUN-14) -> {r.status_code}")
cerrado = r.json()["cerrado"]
ok(cerrado and cerrado["efectivo_esperado"] == esperado and cerrado["efectivo_fisico"] == esperado - 5 and cerrado["diferencia"] == -5,
   f"guarda esperado, contado y diferencia (-$5.00): {cerrado}")
ok(cerrado["responsable"] == "Osvaldo Vazquez", f"con el cajero como responsable: {cerrado['responsable']}")
ok(c.get("/api/ventas/corte", headers=A).json()["cerrado"]["responsable"] == "Osvaldo Vazquez",
   "el Administrador lo consulta desde Ventas")
with SessionLocal() as db:
    fila = db.scalars(select(CorteCaja)).one()
    ok(str(fila.fecha_corte) == HOY and float(fila.devoluciones_efectivo) == corte["devoluciones_efectivo"] and fila.estado == "cerrado",
       "registro en corte_caja con fecha y desglose")
    ok(db.scalars(select(Bitacora).where(Bitacora.accion == "CORTE_CAJA")).first() is not None, "bitácora CORTE_CAJA")
r = c.post("/api/ventas/corte/cerrar", headers=A, json={"efectivo_fisico": esperado})
ok(r.status_code == 409, f"un segundo cierre del mismo día -> 409 ({r.json().get('detail')})")
manana = str(hoy_local() + timedelta(days=1))
r = c.post("/api/ventas/corte/cerrar", headers=A, json={"efectivo_fisico": 0, "fecha": manana})
ok(r.status_code == 400, "no se puede cerrar el corte de un día futuro")
ok(c.get("/api/ventas/corte", headers=A).json()["cerrado"]["id_corte"] == fila.id_corte, "GET /corte muestra el corte cerrado")

# ---------------------------------------------------------------- corte desde Caja (Node)
import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402

SCRIPT_CORTE = r"""
const fs = require("fs"), vm = require("vm");
const [argDatos, raiz] = process.argv.slice(-2);
const corte = JSON.parse(argDatos);
const elementos = {};
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: "", style: {}, children: [], oyentes: {},
  addEventListener(t, f) { (this.oyentes[t] = this.oyentes[t] || []).push(f); }, appendChild() {} };
const ctx = { console, Intl, Date, URLSearchParams, setTimeout() {}, peticiones: [], toasts: [], confirmaciones: [], modales: [],
  Headers: class { constructor(h) { this.h = Object.assign({}, h); } has(k) { return k in this.h; } set(k, v) { this.h[k] = v; } },
  localStorage: { getItem: () => JSON.stringify({ id_usuario: 2, token: "t", rol: "Cajero" }), setItem() {}, removeItem() {} },
  document: { addEventListener() {}, getElementById: el, querySelectorAll: () => [], querySelector: () => ({ checked: true, value: "Efectivo" }),
              createElement: () => el("x" + Math.random()) } };
ctx.window = { location: { protocol: "http:", hostname: "127.0.0.1", port: "8000", origin: "http://127.0.0.1:8000", pathname: "/caja.html", search: "", replace() {} },
  fetch: async (u, o = {}) => {
    ctx.peticiones.push({ url: u.replace("http://127.0.0.1:8000", ""), metodo: o.method || "GET", cuerpo: o.body ? JSON.parse(o.body) : null });
    if ((o.method || "GET") === "POST") return { ok: true, status: 200, json: async () => ({ ...corte, cerrado: { efectivo_esperado: corte.efectivo_esperado, efectivo_fisico: 10, diferencia: 10 - corte.efectivo_esperado, responsable: "Osvaldo Vazquez" } }) };
    return { ok: true, status: 200, json: async () => corte };
  }, addEventListener() {} };
ctx.window.window = ctx.window; ctx.location = ctx.window.location;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/config.js", "utf8"), ctx);
vm.runInContext(`this.fetch = window.fetch; function escaparHtml(t) { return String(t); }
  function abrirModal(id) { modales.push(id); } function cerrarModal() {} function mostrarToast(texto, tipo) { toasts.push({ texto, tipo }); }
  function mostrarConfirmacion(o) { confirmaciones.push(o); }`, ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/caja.js", "utf8"), ctx);
(async () => {
  vm.runInContext("configurarEventos()", ctx);
  for (const f of el("btn-corte-caja").oyentes.click) await f();
  const res = { modal: ctx.modales.slice(-1)[0], esperado: el("corte-esperado-texto").textContent };
  el("corte-fisico-caja").value = "10";
  for (const f of el("corte-fisico-caja").oyentes.input) f();
  res.diferencia = el("corte-diferencia-texto").textContent;
  const postsAntes = ctx.peticiones.filter(p => p.metodo === "POST").length;
  for (const f of el("btn-confirmar-corte").oyentes.click) f();
  res.confirmacion = ctx.confirmaciones[0] && ctx.confirmaciones[0].titulo;
  res.postsAntesDeConfirmar = ctx.peticiones.filter(p => p.metodo === "POST").length - postsAntes;
  await ctx.confirmaciones[0].onConfirmar();
  res.post = ctx.peticiones.filter(p => p.metodo === "POST").slice(-1)[0];
  res.toast = ctx.toasts.slice(-1)[0];
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if shutil.which("node"):
    print("== Corte desde Caja (Node)")
    corte_vacio = {**corte, "cerrado": None}
    salida = subprocess.run([shutil.which("node"), "-e", SCRIPT_CORTE, json.dumps(corte_vacio), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["modal"] == "modal-corte" and f"${corte['efectivo_esperado']:.2f}" in res["esperado"], f"«Corte de caja» muestra el efectivo esperado: {res['esperado']}")
        ok(res["diferencia"].startswith("Diferencia:"), f"al capturar el efectivo físico muestra la diferencia: {res['diferencia']}")
        ok(res["confirmacion"] == "Cerrar corte de caja" and res["postsAntesDeConfirmar"] == 0, "pide confirmación Sí/No antes de cerrar")
        ok(res["post"]["url"] == "/api/ventas/corte/cerrar" and res["post"]["cuerpo"] == {"fecha": corte["fecha"], "efectivo_fisico": 10},
           f"al confirmar cierra el corte: {res['post']['cuerpo']}")
        ok(res["toast"] and res["toast"]["tipo"] == "ok" and "Corte cerrado" in res["toast"]["texto"], "avisa con un toast")

# ---------------------------------------------------------------- frontend estático
print("== Pantalla de ventas")
html = (RAIZ / "frontend" / "ventas.html").read_text(encoding="utf-8")
js = (RAIZ / "frontend" / "js" / "historial_ventas.js").read_text(encoding="utf-8")
ok(all(i in html for i in ('id="tarjeta-brutas"', 'id="tarjeta-deducciones"', 'id="tarjeta-netas"')), "tres tarjetas resumen")
ok('id="modal-devolver"' in html and "Devolver productos" in js and "/devolver" in js, "botón y modal «Devolver productos»")
ok("Corte de caja" in html and "/corte/cerrar" in js, "sección «Corte de caja» para consultar y cerrar")
caja_html = (RAIZ / "frontend" / "caja.html").read_text(encoding="utf-8")
ok('id="btn-corte-caja"' in caja_html and 'id="modal-corte"' in caja_html, "caja.html tiene el botón y el modal «Corte de caja»")
ok(js.count("mostrarConfirmacion(") >= 3, "cancelar, devolver y cerrar corte piden confirmación Sí/No (RF 14)")
ok("alert(" not in js, "sin alert() en el historial")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

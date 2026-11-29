"""
Prueba: después de cerrar el corte del día, el cobro se bloquea (bug exploratorio 11).

Decisión documentada en el README (RF 9): UN corte por día y, una vez cerrado, no se registran
más ventas ese día ("El corte de hoy ya se cerró"). Así el efectivo contado del corte siempre
corresponde a todas las ventas del día. Se comprueba que:
  - antes del corte se cobra normal; el corte de AYER no bloquea el día de hoy;
  - al cerrar el corte de hoy, /cobrar responde 409 con el aviso (Cajero y Administrador) y no
    se guarda la venta ni se descuenta inventario;
  - productos-disponibles avisa (corte_cerrado / aviso_corte) y caja.js deshabilita Cobrar,
    muestra el aviso y no abre el cobro.

Uso (desde backend/):  python3 pruebas/prueba_corte_bloquea_cobro.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_corte_cobro.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import CorteCaja, LoteInsumo, Venta  # noqa: E402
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
catalogo = c.get("/api/ventas/productos-disponibles", headers=K).json()
AMERICANO = next(p["id_producto"] for p in catalogo["productos"] if p["nombre"] == "Café americano")


def cobrar(cab=K):
    return c.post("/api/ventas/cobrar", headers=cab, json={"forma_pago": "Efectivo", "monto_recibido": 50,
                                                          "detalles": [{"id_producto": AMERICANO, "cantidad": 1}]})


def ventas_y_stock():
    with SessionLocal() as db:
        return (db.scalar(select(func.count(Venta.id_venta))),
                float(db.scalar(select(func.sum(LoteInsumo.cantidad_disponible)))))


print("== Antes del corte")
ok(catalogo["corte_cerrado"] is False and catalogo["aviso_corte"] is None, "productos-disponibles: corte_cerrado = false")
with SessionLocal() as db:   # un corte cerrado AYER no afecta hoy
    db.add(CorteCaja(id_usuario=1, fecha_corte=hoy_local() - timedelta(days=1), efectivo_esperado=0, efectivo_fisico=0, diferencia=0))
    db.commit()
r = cobrar()
ok(r.status_code == 201, f"con el corte de AYER cerrado, hoy se cobra normal: {r.status_code}")

print("== Se cierra el corte de hoy")
esperado = c.get("/api/ventas/corte", headers=K).json()["efectivo_esperado"]
r = c.post("/api/ventas/corte/cerrar", headers=K, json={"efectivo_fisico": esperado})
ok(r.status_code == 200 and r.json()["cerrado"], f"corte de hoy cerrado por el Cajero (esperado ${esperado:.2f})")

print("== Después del corte: no se cobra")
antes = ventas_y_stock()
r = cobrar()
ok(r.status_code == 409 and r.json()["detail"].startswith("El corte de hoy ya se cerró") and r.json().get("corte_cerrado") is True,
   f"Cajero -> 409: {r.json().get('detail')}")
r = cobrar(A)
ok(r.status_code == 409 and r.json().get("corte_cerrado") is True, "Administrador también -> 409")
ok(ventas_y_stock() == antes, "no se guardó ninguna venta ni se descontó inventario")
cat = c.get("/api/ventas/productos-disponibles", headers=K).json()
ok(cat["corte_cerrado"] is True and cat["aviso_corte"].startswith("El corte de hoy ya se cerró"), f"productos-disponibles avisa: {cat['aviso_corte']}")
ok(c.post("/api/ventas/validar-comanda", headers=K, json={"items": []}).status_code == 200, "validar-comanda sigue respondiendo (solo el cobro se bloquea)")
corte = c.get("/api/ventas/corte", headers=K).json()
ok(corte["efectivo_esperado"] == esperado and corte["cerrado"]["efectivo_esperado"] == esperado,
   "el corte cerrado sigue cuadrando: no entró efectivo después del cierre")
r = c.post("/api/ventas/corte/cerrar", headers=K, json={"efectivo_fisico": 0})
ok(r.status_code == 409, "un segundo cierre del mismo día -> 409 (un corte por día)")

print("== caja.js")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argCerrado, argAbierto, raiz] = process.argv.slice(-3);
function caja(datos) {
  const elementos = {}, toasts = [], modales = [];
  const nuevo = id => ({ id, innerHTML: "", textContent: "", value: "", style: {}, className: "", disabled: false, dataset: {}, hijos: [],
    classList: { add() {}, remove() {}, toggle() {} }, addEventListener() {}, appendChild(h) { this.hijos.push(h); }, querySelectorAll: () => [], setAttribute() {} });
  const el = id => elementos[id] = elementos[id] || nuevo(id);
  const ctx = { console, setTimeout() {}, clearTimeout() {}, URLSearchParams, window: { location: { search: "" } },
    document: { addEventListener(t, f) { if (t === "DOMContentLoaded") ctx.alCargar = f; }, getElementById: el,
                createElement: () => nuevo(""), querySelectorAll: () => [], querySelector: () => ({ value: "Efectivo" }) },
    fetch: async () => ({ ok: true, status: 200, json: async () => datos }),
    API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => (d && d.detail) || r,
    mensajeExcepcion: (e, r) => r, obtenerUsuario: () => ({ rol: "Cajero", id_usuario: 2 }),
    abrirModal: id => modales.push(id), cerrarModal() {}, mostrarConfirmacion() {}, mostrarToast: (t, tipo) => toasts.push([t, tipo]) };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(raiz + "/frontend/js/caja.js", "utf8"), ctx);
  return { ctx, el, toasts, modales };
}
(async () => {
  const res = {};
  for (const [nombre, datos] of [["cerrado", JSON.parse(argCerrado)], ["abierto", JSON.parse(argAbierto)]]) {
    const c = caja(datos);
    c.ctx.alCargar();
    await new Promise(r => setTimeout(r, 30));
    vm.runInContext("comanda = [{ id_producto: 1, nombre: 'Café americano', precio: 35, cantidad: 1 }]", c.ctx);
    vm.runInContext("abrirCobro()", c.ctx);
    res[nombre] = { cobrarDeshabilitado: c.el("btn-abrir-cobro").disabled, titulo: c.el("btn-abrir-cobro").title,
                    aviso: c.el("aviso-corte").textContent, avisoVisible: c.el("aviso-corte").style.display,
                    modales: c.modales, toasts: c.toasts };
  }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de caja.js)")
else:
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(cat), json.dumps(catalogo), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ce = res["cerrado"]
        ok(ce["cobrarDeshabilitado"] and ce["titulo"].startswith("El corte de hoy ya se cerró"), "corte cerrado: «Cobrar» deshabilitado con el motivo")
        ok(ce["avisoVisible"] == "block" and ce["aviso"].startswith("El corte de hoy ya se cerró"), f"aviso visible en la comanda: «{ce['aviso']}»")
        ok("modal-cobro" not in ce["modales"] and ce["toasts"] and ce["toasts"][0][1] == "error", "abrirCobro() no abre el cobro y avisa")
        ab = res["abierto"]
        ok(not ab["cobrarDeshabilitado"] and ab["avisoVisible"] == "none" and "modal-cobro" in ab["modales"],
           "sin corte cerrado: «Cobrar» habilitado, sin aviso, abre el cobro")
html = (RAIZ / "frontend" / "caja.html").read_text(encoding="utf-8")
ok('id="aviso-corte"' in html, "caja.html tiene el aviso del corte")
readme = (RAIZ / "README.md").read_text(encoding="utf-8")
ok("una vez cerrado, el cobro de ese día queda bloqueado" in readme, "la decisión está documentada en el README")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

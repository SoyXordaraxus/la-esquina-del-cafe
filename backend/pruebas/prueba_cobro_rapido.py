"""
Prueba de CP-NFUN-07 (RF 16): una venta de un solo producto se completa en máximo
3 interacciones con cualquier forma de pago:

    producto -> Cobrar -> Pago exacto | Tarjeta | $50 / $100 / $200 / $500

  - Ningún alert(): los avisos son toasts que desaparecen solos (no suman toques).
  - Los billetes solo se habilitan si alcanzan para el total; el cambio sale en el toast.
  - Enter en el monto recibido confirma; se conserva la protección contra doble cobro.
  - El backend acepta los cobros que arman los botones rápidos.

Uso (desde backend/):  python3 pruebas/prueba_cobro_rapido.py
Requiere Node para la parte de caja.js (si no está, esa parte se omite).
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_cobro_rapido.db"

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


print("== Estático")
caja_js = (RAIZ / "frontend" / "js" / "caja.js").read_text(encoding="utf-8")
caja_html = (RAIZ / "frontend" / "caja.html").read_text(encoding="utf-8")
ok("alert(" not in caja_js and "confirm(" not in caja_js.replace("mostrarConfirmacion", ""), "caja.js no usa alert() ni confirm()")
ok(all(f'id="{i}"' in caja_html for i in ("btn-pago-exacto", "btn-pago-tarjeta")) and
   all(f'data-billete="{b}"' in caja_html for b in (50, 100, 200, 500)), "el modal tiene Pago exacto, Tarjeta y billetes $50/$100/$200/$500")
ok('id="btn-confirmar-pago"' in caja_html and 'id="input-recibido"' in caja_html, "se conserva la captura manual + Confirmar pago")

CATALOGO = {
    "productos": [
        {"id_producto": 1, "nombre": "Café americano", "categoria": "Bebidas calientes", "precio": 35, "disponible": True, "max_porciones": 50,
         "receta": [{"id_insumo": 1, "cantidad": 18}]},
        {"id_producto": 2, "nombre": "Frappé", "categoria": "Bebidas calientes", "precio": 60, "disponible": True, "max_porciones": 50,
         "receta": [{"id_insumo": 1, "cantidad": 18}]},
    ],
    "stock_insumos": {"1": 5000},
}

SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argDatos, raiz] = process.argv.slice(-2);
const catalogo = JSON.parse(argDatos);
const { validarDoble } = require(raiz + "/backend/pruebas/datos/doble_validar_comanda.js");
let toques = 0;
function crearEl(id, extra = {}) {
  return Object.assign({ id, _html: "", get innerHTML() { return this._html; }, set innerHTML(v) { this._html = v; this.children = []; },
    textContent: "", value: "", style: {}, disabled: false, title: "", children: [], dataset: {}, oyentes: {},
    addEventListener(t, f) { (this.oyentes[t] = this.oyentes[t] || []).push(f); },
    appendChild(h) { this.children.push(h); } }, extra);
}
const elementos = {};
const el = id => elementos[id] = elementos[id] || crearEl(id);
const billetes = [50, 100, 200, 500].map(b => crearEl("billete-" + b, { dataset: { billete: String(b) } }));
const radios = [crearEl("r-ef", { value: "Efectivo", checked: true }), crearEl("r-tj", { value: "Tarjeta externa", checked: false })];
const ctx = { console, Intl, Date, URLSearchParams, setTimeout() {}, setInterval() {}, peticiones: [], toasts: [], alertas: [], modales: { abiertos: [], cerrados: [] },
  Headers: class { constructor(h) { this.h = Object.assign({}, h); } has(k) { return k in this.h; } set(k, v) { this.h[k] = v; } },
  localStorage: { getItem: () => JSON.stringify({ id_usuario: 2, token: "t", rol: "Cajero", nombre: "K" }), setItem() {}, removeItem() {} },
  alert: m => ctx.alertas.push(m), confirm: () => true,
  document: { addEventListener() {}, getElementById: el,
    querySelectorAll: sel => sel === ".btn-billete" ? billetes : (sel.startsWith('input[name="forma_pago"]') ? radios : []),
    querySelector: sel => sel.includes(":checked") ? radios.find(r => r.checked) : radios.find(r => sel.includes(r.value)),
    createElement: t => crearEl("nuevo-" + t) },
};
let respuestaCobro = [201, { id_venta: 41, cambio: 0 }];
let resolverPendiente = null;
ctx.window = { location: { protocol: "http:", hostname: "127.0.0.1", port: "8000", origin: "http://127.0.0.1:8000", pathname: "/caja.html", search: "", replace() {} },
  fetch: async (u, o = {}) => {
    if (u.endsWith("/validar-comanda")) return { ok: true, status: 200, json: async () => validarDoble(catalogo, JSON.parse(o.body)) };
    ctx.peticiones.push({ url: u.replace("http://127.0.0.1:8000", ""), metodo: o.method || "GET", cuerpo: o.body ? JSON.parse(o.body) : null });
    if ((o.method || "GET") === "POST") {
      if (resolverPendiente === "esperar") await new Promise(r => { resolverPendiente = r; });
      const [status, cuerpo] = respuestaCobro;
      return { ok: status < 400, status, json: async () => cuerpo };
    }
    return { ok: true, status: 200, json: async () => catalogo };
  }, addEventListener() {} };
ctx.window.window = ctx.window; ctx.location = ctx.window.location;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/config.js", "utf8"), ctx);
vm.runInContext(`this.fetch = window.fetch;
  function escaparHtml(t) { return String(t); }
  function abrirModal(id) { modales.abiertos.push(id); } function cerrarModal(id) { modales.cerrados.push(id); }
  function mostrarToast(texto, tipo) { toasts.push({ texto, tipo }); }
  function idUsuarioActual() { return 2; } function obtenerUsuario() { return { id_usuario: 2 }; }`, ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/caja.js", "utf8"), ctx);
const esperar = () => new Promise(r => setImmediate(r));
const tocar = async (elemento, evento = "click", arg = {}) => { toques++; for (const f of elemento.oyentes[evento] || []) await f(arg); await esperar(); };
const botonProducto = n => elementos["productos-grid"].children.find(b => b.innerHTML.includes(n));
const posts = () => ctx.peticiones.filter(p => p.metodo === "POST");
(async () => {
  await vm.runInContext("cargarProductos()", ctx);
  vm.runInContext("configurarEventos()", ctx);
  const res = {};
  async function venta(producto, boton, respuesta) {
    respuestaCobro = respuesta; toques = 0;
    const antes = posts().length, toastsAntes = ctx.toasts.length;
    await tocar(botonProducto(producto));          // 1. producto
    await vm.runInContext("colaComanda", ctx);
    await tocar(el("btn-abrir-cobro"));            // 2. Cobrar
    const billetesHabilitados = billetes.filter(b => !b.disabled).map(b => b.dataset.billete);
    await tocar(boton);                            // 3. forma de pago
    return { toques, posts: posts().length - antes, cuerpo: posts().slice(-1)[0].cuerpo, billetesHabilitados,
             toast: ctx.toasts.slice(toastsAntes), comanda: vm.runInContext("comanda.length", ctx),
             modalCerrado: ctx.modales.cerrados.slice(-1)[0] === "modal-cobro" };
  }
  res.exacto = await venta("Café americano", el("btn-pago-exacto"), [201, { id_venta: 41, cambio: 0 }]);
  res.tarjeta = await venta("Café americano", el("btn-pago-tarjeta"), [201, { id_venta: 42, cambio: 0 }]);
  res.billete100 = await venta("Café americano", billetes[1], [201, { id_venta: 43, cambio: 65 }]);
  res.frappe200 = await venta("Frappé", billetes[2], [201, { id_venta: 44, cambio: 140 }]);
  // Enter en el monto recibido
  toques = 0;
  await tocar(botonProducto("Café americano"));
  await vm.runInContext("colaComanda", ctx);
  await tocar(el("btn-abrir-cobro"));
  el("input-recibido").value = "40";
  respuestaCobro = [201, { id_venta: 45, cambio: 5 }];
  const antesEnter = posts().length;
  for (const f of el("input-recibido").oyentes["keydown"] || []) await f({ key: "Enter", preventDefault() {} });
  await esperar();
  res.enter = { posts: posts().length - antesEnter, cuerpo: posts().slice(-1)[0].cuerpo };
  // Doble toque: el segundo no cobra otra vez
  await tocar(botonProducto("Café americano"));
  await vm.runInContext("colaComanda", ctx);
  await tocar(el("btn-abrir-cobro"));
  resolverPendiente = "esperar";
  const antesDoble = posts().length;
  const primero = tocar(el("btn-pago-exacto"));
  await esperar();
  res.botonesBloqueados = el("btn-pago-tarjeta").disabled && billetes.every(b => b.disabled);
  await tocar(el("btn-pago-exacto"));
  await tocar(el("btn-pago-tarjeta"));
  resolverPendiente(); await primero; resolverPendiente = null;
  res.doble = posts().length - antesDoble;
  // Comanda vacía: aviso sin bloquear
  const toastsAntes = ctx.toasts.length;
  await tocar(el("btn-abrir-cobro"));
  res.vacia = ctx.toasts.slice(toastsAntes);
  res.alertas = ctx.alertas;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""

NODE = shutil.which("node")
if not NODE:
    print("== Node no está instalado: se omiten las pruebas de caja.js")
else:
    print("== caja.js: conteo de toques (Node)")
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(CATALOGO), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1500:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        for nombre, forma, monto in (("exacto", "Efectivo", 35), ("tarjeta", "Tarjeta externa", None),
                                     ("billete100", "Efectivo", 100), ("frappe200", "Efectivo", 200)):
            v = res[nombre]
            ok(v["toques"] == 3 and v["posts"] == 1, f"{nombre}: venta completa en {v['toques']} toques (1 cobro enviado)")
            ok(v["cuerpo"]["forma_pago"] == forma and (monto is None or v["cuerpo"]["monto_recibido"] == monto),
               f"{nombre}: envía {v['cuerpo']['forma_pago']} con monto {v['cuerpo'].get('monto_recibido')}")
            ok(v["modalCerrado"] and v["comanda"] == 0 and len(v["toast"]) == 1 and v["toast"][0]["tipo"] == "ok",
               f"{nombre}: cierra el modal, vacía la comanda y avisa con un toast: «{v['toast'][0]['texto'] if v['toast'] else ''}»")
        ok(res["exacto"]["billetesHabilitados"] == ["50", "100", "200", "500"], "total $35: los 4 billetes se habilitan")
        ok(res["frappe200"]["billetesHabilitados"] == ["100", "200", "500"], f"total $60: $50 deshabilitado -> {res['frappe200']['billetesHabilitados']}")
        ok("Cambio: $65.00" in res["billete100"]["toast"][0]["texto"], f"el cambio aparece en el toast: {res['billete100']['toast'][0]['texto']}")
        ok("tarjeta" in res["tarjeta"]["toast"][0]["texto"].lower(), "con tarjeta el toast lo indica")
        ok(res["enter"]["posts"] == 1 and res["enter"]["cuerpo"]["monto_recibido"] == 40, "Enter en el monto recibido confirma el cobro")
        ok(res["botonesBloqueados"], "mientras se cobra, los demás botones de cobro quedan deshabilitados")
        ok(res["doble"] == 1, f"doble toque: se envía un solo cobro ({res['doble']})")
        ok(len(res["vacia"]) == 1 and res["vacia"][0]["tipo"] == "aviso", f"comanda vacía: aviso no bloqueante «{res['vacia'][0]['texto'] if res['vacia'] else ''}»")
        ok(res["alertas"] == [], "ningún alert() en todo el flujo")

print("== Backend: acepta los cobros de los botones rápidos")
from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402

seed.poblar_base(con_ventas=False)
c = TestClient(app)
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
americano = next(p for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"] if p["nombre"] == "Café americano")
det = [{"id_producto": americano["id_producto"], "cantidad": 1}]
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 35, "detalles": det})
ok(r.status_code == 201 and r.json()["cambio"] == 0, "Pago exacto -> 201, cambio $0")
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Tarjeta externa", "detalles": det})
ok(r.status_code == 201 and r.json()["forma_pago"] == "Tarjeta externa", "Tarjeta -> 201")
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 100, "detalles": det})
ok(r.status_code == 201 and r.json()["cambio"] == 65, f"billete $100 -> 201, cambio ${r.json().get('cambio')}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

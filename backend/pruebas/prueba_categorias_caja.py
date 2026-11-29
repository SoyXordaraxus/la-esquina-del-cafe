"""
Prueba de las pestañas de categorías de Caja (bug exploratorio 8).

Caja tenía tres pestañas fijas en el HTML (Bebidas calientes, Bebidas frías, Alimentos): los
productos de "Panadería" o "Repostería" no aparecían y no se podían vender. Ahora:
  - /api/ventas/productos-disponibles devuelve "categorias": las de los productos ACTIVOS
    (orden conocido primero, las demás por nombre); una categoría sin productos activos no sale;
  - caja.js genera las pestañas con esa lista (sin lista fija), escapa los nombres y al tocar
    una pestaña muestra sus productos; esos productos se pueden cobrar.

Uso (desde backend/):  python3 pruebas/prueba_categorias_caja.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_categorias_caja.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
ins = {i["nombre"]: i["id_insumo"] for i in c.get("/api/catalogos/insumos", headers=A).json()["insumos"]}


def alta(nombre, categoria, receta):
    r = c.post("/api/catalogos/productos", headers=A, json={"nombre": nombre, "categoria": categoria, "precio_venta": 20,
                                                            "receta": [{"id_insumo": ins[i], "cantidad_necesaria": q} for i, q in receta]})
    ok(r.status_code == 201, f"alta de «{nombre}» ({categoria})")
    return r.json().get("id_producto")


alta("Concha", "Panadería", [("Harina de trigo", 60), ("Azúcar", 15)])
alta("Brownie", "Repostería", [("Harina de trigo", 30), ("Mantequilla", 15), ("Huevo", 1)])
ID_SALADO = alta("Bolillo salado", "Salados", [("Harina de trigo", 50)])
c.patch(f"/api/catalogos/productos/{ID_SALADO}/estado", headers=A, json={"estado": "inactivo"})
alta("Pan de muerto", "Temporada <b>", [("Harina de trigo", 80)])

print("== Backend: categorías de los productos activos")
datos = c.get("/api/ventas/productos-disponibles", headers=K).json()
cats = datos["categorias"]
ok(cats == ["Bebidas calientes", "Bebidas frías", "Alimentos", "Panadería", "Repostería", "Temporada <b>"],
   f"orden: conocidas primero y las demás por nombre: {cats}")
ok("Salados" not in cats, "una categoría cuyo único producto está inactivo no aparece")
ok({p["categoria"] for p in datos["productos"]} == set(cats), "cada producto activo tiene su pestaña")

print("== Los productos de Panadería y Repostería se pueden vender")
prods = {p["nombre"]: p for p in datos["productos"]}
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 40, "detalles": [
    {"id_producto": prods["Concha"]["id_producto"], "cantidad": 1}, {"id_producto": prods["Brownie"]["id_producto"], "cantidad": 1}]})
ok(r.status_code == 201, f"cobro de una Concha y un Brownie -> {r.status_code}")

print("== caja.js genera las pestañas")
html = (RAIZ / "frontend" / "caja.html").read_text(encoding="utf-8")
barra = html[html.index('id="categorias-bar"'):html.index("</div>", html.index('id="categorias-bar"'))]
ok("data-cat=" not in barra, "caja.html ya no trae pestañas fijas")
menu = (RAIZ / "frontend" / "js" / "menu.js").read_text(encoding="utf-8")
escapar = menu[menu.index("function escaparHtml"):menu.index("\n}\n", menu.index("function escaparHtml")) + 3]

NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argEscapar, argDatos, raiz] = process.argv.slice(-3);
const elementos = {};
const nuevo = id => ({ id, innerHTML: "", textContent: "", value: "", style: {}, className: "", disabled: false, dataset: {}, hijos: [],
  classList: { add() {}, remove() {}, toggle() {} }, addEventListener(t, f) { this["on" + t] = f; },
  appendChild(h) { this.hijos.push(h); }, querySelectorAll: () => [], setAttribute() {} });
const el = id => elementos[id] = elementos[id] || nuevo(id);
const ctx = { console, setTimeout() {}, clearTimeout() {}, URLSearchParams, window: { location: { search: "" } },
  document: { addEventListener(t, f) { if (t === "DOMContentLoaded") ctx.alCargar = f; }, getElementById: el,
              createElement: () => nuevo(""), querySelectorAll: () => [], querySelector: () => null },
  fetch: async (u, o = {}) => ({ ok: true, status: 200, json: async () => u.endsWith("/productos-disponibles") ? JSON.parse(argDatos) : {} }),
  API_BASE: "", leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
  obtenerUsuario: () => ({ rol: "Cajero", id_usuario: 2 }), abrirModal() {}, cerrarModal() {}, mostrarConfirmacion() {} };
vm.createContext(ctx);
vm.runInContext(argEscapar, ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/caja.js", "utf8"), ctx);
(async () => {
  ctx.alCargar();
  await new Promise(r => setTimeout(r, 30));
  const res = {};
  const barra = el("categorias-bar").innerHTML;
  res.pestanas = [...barra.matchAll(/data-cat="([^"]*)"/g)].map(m => m[1]);
  res.activa = (barra.match(/aria-pressed="true" data-cat="([^"]*)"/) || [])[1];
  res.barra = barra;
  const nombres = () => el("productos-grid").hijos.map(h => (h.innerHTML.match(/prod-nombre">([^<]*)</) || [])[1]);
  res.inicial = nombres();
  const tocar = cat => { el("productos-grid").hijos = []; el("categorias-bar").onclick({ target: { closest: () => ({ dataset: { cat } }) } }); };
  tocar("Panadería"); res.panaderia = nombres(); res.activaTras = (el("categorias-bar").innerHTML.match(/aria-pressed="true" data-cat="([^"]*)"/) || [])[1];
  tocar("Repostería"); res.reposteria = nombres();
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de caja.js)")
else:
    salida = subprocess.run([NODE, "-e", SCRIPT, escapar, json.dumps(datos), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["pestanas"] == ["Bebidas calientes", "Bebidas frías", "Alimentos", "Panadería", "Repostería", "Temporada &lt;b&gt;"],
           f"pestañas generadas: {res['pestanas']}")
        ok("<b>" not in res["barra"], "el nombre de la categoría va escapado")
        ok(res["activa"] == "Bebidas calientes" and "Café americano" in res["inicial"], f"primera pestaña activa: {res['activa']} {res['inicial']}")
        ok(res["panaderia"] == ["Concha"] and res["activaTras"] == "Panadería", f"tocar Panadería muestra {res['panaderia']}")
        ok(res["reposteria"] == ["Brownie"], f"tocar Repostería muestra {res['reposteria']}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

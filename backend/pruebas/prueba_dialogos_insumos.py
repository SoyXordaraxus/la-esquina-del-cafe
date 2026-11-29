"""
Prueba de los diálogos de Insumos y de la nota "no se puede deshacer" (bug exploratorio 4).

  - Un insumo que usan productos activos no se puede eliminar NI desactivar: el diálogo de
    Eliminar ya no ofrece "Desactivar"; dice que primero hay que desactivar o cambiar esos
    productos y los lista. Lo mismo al tocar Desactivar. El backend también los lista (409).
  - Un insumo con historial pero sin productos activos sigue ofreciendo Desactivar.
  - menu.js: "Esta acción no se puede deshacer" solo aparece en acciones irreversibles
    (eliminar, cancelar venta, devolución, cerrar corte, registrar merma); Desactivar
    insumo/producto/usuario no la lleva (se puede reactivar).

Uso (desde backend/):  python3 pruebas/prueba_dialogos_insumos.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_dialogos_insumos.db"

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
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
insumos = c.get("/api/catalogos/insumos", headers=A).json()
por_nombre = {i["nombre"]: i for i in insumos["insumos"]}
LECHE, ARROZ = por_nombre["Leche entera"], por_nombre["Arroz a granel"]

print("== Backend")
ok(LECHE["usado_en_productos_activos"] == ["Capuchino", "Frappé", "Latte"] and not LECHE["puede_desactivar"],
   "Leche: la usan Capuchino, Frappé y Latte -> puede_desactivar = false")
ok(ARROZ["puede_desactivar"] and not ARROZ["usado_en_productos_activos"], "Arroz: con historial pero sin productos activos -> se puede desactivar")
r = c.delete(f"/api/catalogos/insumos/{LECHE['id_insumo']}", headers=A)
ok(r.status_code == 409 and "Capuchino, Frappé, Latte" in r.json()["detail"] and "Desactivar" not in r.json()["detail"],
   f"DELETE -> 409 con los productos, sin sugerir Desactivar: {r.json()['detail']}")
r = c.patch(f"/api/catalogos/insumos/{LECHE['id_insumo']}/estado", headers=A, json={"estado": "Inactivo"})
ok(r.status_code == 409 and "Capuchino" in r.json()["detail"], "PATCH Inactivo -> 409 (Desactivar también bloqueado)")

# ---------------------------------------------------------------- frontend
menu = (RAIZ / "frontend" / "js" / "menu.js").read_text(encoding="utf-8")
seccion = menu[menu.index("/* ---------- Modal M1_Confirmacion"):menu.index("/* ---------- Sesión")]
ok('nota = ""' in seccion and "irreversible = false" in seccion and "Esta acción no se puede deshacer" in seccion,
   "menu.js: la nota por omisión es vacía; solo irreversible: true muestra «Esta acción no se puede deshacer»")

# Cada llamada a mostrarConfirmacion: ¿lleva irreversible: true?
FUENTES = {f: (RAIZ / "frontend" / "js" / f).read_text(encoding="utf-8")
           for f in ("insumos.js", "productos.js", "historial_ventas.js", "caja.js", "mermas.js", "usuarios.js")}


def llamadas(archivo):
    texto = FUENTES[archivo]
    salida = []
    for m in re.finditer(r"mostrarConfirmacion\(\{", texto):
        prof, i = 0, m.end() - 1
        while True:
            prof += {"{": 1, "}": -1}.get(texto[i], 0)
            if prof == 0:
                break
            i += 1
        salida.append(texto[m.start():i])
    return salida


def con_texto(archivo, fragmento):
    return [ll for ll in llamadas(archivo) if fragmento in ll]


IRREVERSIBLES = [("insumos.js", "Sí, eliminar insumo"), ("productos.js", "Sí, eliminar producto"),
                 ("historial_ventas.js", "Sí, cancelar venta"), ("historial_ventas.js", "Sí, devolver"),
                 ("historial_ventas.js", "Sí, cerrar corte"), ("caja.js", "Sí, cerrar corte"), ("mermas.js", "Sí, registrar merma")]
for archivo, boton in IRREVERSIBLES:
    ll = con_texto(archivo, boton)
    ok(ll and all("irreversible: true" in x for x in ll), f"{archivo} «{boton}»: irreversible")
REVERSIBLES = [("insumos.js", "Sí, desactivar"), ("productos.js", "Sí, desactivar"), ("usuarios.js", "Sí, desactivar"),
               ("caja.js", "Cancelar comanda")]
for archivo, texto in REVERSIBLES:
    ll = con_texto(archivo, texto)
    ok(ll and not any("irreversible" in x or "no se puede deshacer" in x for x in ll), f"{archivo} «{texto}»: sin nota de irreversible")

NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argSeccion, argInsumos, raiz] = process.argv.slice(-3);
const elementos = {};
const nuevo = id => ({ id, innerHTML: "", textContent: "", value: "", style: {}, className: "", attrs: {},
  classList: { add() {}, remove() {} }, setAttribute(k, v) { this.attrs[k] = v; },
  addEventListener(t, f) { this["on" + t] = f; }, click() { this.onclick && this.onclick(); } });
const el = id => elementos[id] = elementos[id] || nuevo(id);   // la página y el modal se crean a pedido
const document = {
  getElementById: el, querySelector: () => null, querySelectorAll: () => [],
  body: { classList: { add() {}, remove() {} },
          appendChild(div) { elementos[div.id] = div;
            // los ids que menu.js pone en el innerHTML del modal
            for (const id of ["m1-titulo", "m1-mensaje", "m1-nota", "m1-no", "m1-si"]) elementos[id] = nuevo(id); } },
  createElement: () => nuevo(""), addEventListener() {},
};
const peticiones = [];
const ctx = { console, document, window: { location: { search: "" } }, setTimeout() {}, URLSearchParams,
  fetch: async (u, o = {}) => { peticiones.push([o.method || "GET", u]); return { ok: true, status: 200, json: async () => JSON.parse(argInsumos) }; },
  API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r };
vm.createContext(ctx);
vm.runInContext(argSeccion + "\nfunction abrirModal() {}\nfunction cerrarModal() {}", ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/insumos.js", "utf8"), ctx);
const dialogo = () => ({ titulo: el("m1-titulo").textContent, mensaje: el("m1-mensaje").textContent,
  nota: el("m1-nota").style.display === "none" ? "" : el("m1-nota").textContent,
  botonSi: el("m1-si").style.display === "none" ? null : el("m1-si").textContent, botonNo: el("m1-no").textContent });
(async () => {
  await vm.runInContext("cargarInsumos()", ctx);
  const datos = JSON.parse(argInsumos).insumos;
  const id = n => datos.find(i => i.nombre === n).id_insumo;
  const res = {};
  vm.runInContext(`confirmarEliminarInsumo(${id("Leche entera")})`, ctx); res.eliminarLeche = dialogo();
  vm.runInContext(`confirmarDesactivarInsumo(${id("Leche entera")})`, ctx); res.desactivarLeche = dialogo();
  vm.runInContext(`confirmarEliminarInsumo(${id("Arroz a granel")})`, ctx); res.eliminarArroz = dialogo();
  vm.runInContext(`confirmarDesactivarInsumo(${id("Arroz a granel")})`, ctx); res.desactivarArroz = dialogo();
  vm.runInContext(`mostrarConfirmacion({ titulo: "Eliminar", irreversible: true })`, ctx); res.irreversible = dialogo();
  vm.runInContext(`mostrarConfirmacion({ titulo: "Algo" })`, ctx); res.porOmision = dialogo();
  res.envios = peticiones.filter(p => p[0] !== "GET").length;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("== Node no está instalado: se omite la parte de insumos.js / menu.js")
else:
    print("== Frontend (Node): insumos.js con el diálogo real de menu.js")
    salida = subprocess.run([NODE, "-e", SCRIPT, seccion, json.dumps(insumos), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        e = res["eliminarLeche"]
        ok(e["titulo"] == "No se puede eliminar «Leche entera»" and "Capuchino, Frappé, Latte" in e["mensaje"]
           and "Primero desactiva esos productos o cambia sus recetas" in e["mensaje"] and e["botonSi"] is None and e["botonNo"] == "Entendido",
           f"Eliminar Leche: lista los productos, sin botón «Desactivar»: {e}")
        d = res["desactivarLeche"]
        ok(d["titulo"] == "No se puede desactivar «Leche entera»" and "Capuchino" in d["mensaje"] and d["botonSi"] is None,
           f"Desactivar Leche: informa que está bloqueado: {d}")
        a = res["eliminarArroz"]
        ok(a["botonSi"] == "Desactivar" and "puedes desactivarlo" in a["mensaje"] and "no se puede deshacer" not in a["nota"],
           f"Eliminar Arroz (historial, sin productos activos): ofrece Desactivar: {a}")
        da = res["desactivarArroz"]
        ok(da["botonSi"] == "Sí, desactivar" and da["nota"] == "Puedes volver a activarlo cuando quieras.",
           f"Desactivar Arroz: sin «no se puede deshacer» ({da['nota']})")
        ok(res["irreversible"]["nota"] == "Esta acción no se puede deshacer", "irreversible: true -> «Esta acción no se puede deshacer»")
        ok(res["porOmision"]["nota"] == "", "por omisión el diálogo no lleva esa nota")
        ok(res["envios"] == 0, "abrir los diálogos no envía nada al backend")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

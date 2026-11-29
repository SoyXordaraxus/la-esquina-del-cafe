"""
Prueba de CP-FUN-03 (recomendación del tester): nombres de insumo claros y unidad base
visible en todos los selectores de insumo (recetas, recepción y mermas).

  - Recetas: "Yogur natural (envase de 150 g) · pza" y la ayuda
    "Cantidad en {unidad base} por porción" (cambia al elegir otro insumo).
  - Recepción: "Leche entera · ml".  Mermas: el lote muestra el saldo con su unidad.

Uso (desde backend/):  python3 pruebas/prueba_unidades_selectores.py
Usa una base SQLite temporal para obtener el catálogo real; requiere Node.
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_unidades.db"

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
insumos = c.get("/api/catalogos/insumos?incluir_inactivos=false", headers=A).json()
catalogo_recepcion = c.get("/api/almacen/catalogos", headers=A).json()
lotes = c.get("/api/almacen/lotes", headers=A).json()

print("== Catálogo")
nombres = {i["nombre"]: i["unidad_medida"] for i in insumos["insumos"]}
ok(nombres.get("Yogur natural (envase de 150 g)") == "pza", "existe «Yogur natural (envase de 150 g)» con unidad base pza")
ok(all(i.get("unidad_medida") for i in catalogo_recepcion["insumos"]), "el catálogo de Recepción trae la unidad base de cada insumo")

SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argDatos, raiz] = process.argv.slice(-2);
const datos = JSON.parse(argDatos);
function nuevoEl(id) {
  const e = { id, innerHTML: "", textContent: "", value: "", style: {}, placeholder: "", title: "", children: [], oyentes: {},
    addEventListener(t, f) { (this.oyentes[t] = this.oyentes[t] || []).push(f); }, appendChild(h) { this.children.push(h); },
    reset() {}, focus() {}, remove() {} };
  // querySelector devuelve sub-elementos estables por selector (suficiente para crearFilaReceta)
  e._hijos = {};
  e.querySelector = sel => e._hijos[sel] = e._hijos[sel] || nuevoEl(sel);
  return e;
}
function contexto(archivo, respuestas) {
  const elementos = {};
  const el = id => elementos[id] = elementos[id] || nuevoEl(id);
  const ctx = { console, URLSearchParams, setTimeout() {}, elementos,
    document: { addEventListener() {}, getElementById: el, createElement: t => nuevoEl(t), querySelectorAll: () => [] },
    window: { location: { search: "" } },
    fetch: async (u) => { const k = Object.keys(respuestas).find(r => u.endsWith(r)); return { ok: true, status: 200, json: async () => respuestas[k] || {} }; },
    API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
    obtenerUsuario: () => ({ rol: "Administrador", id_usuario: 1 }), abrirModal() {}, cerrarModal() {}, mostrarConfirmacion() {} };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(raiz + "/frontend/js/" + archivo, "utf8"), ctx);
  return ctx;
}
(async () => {
  const res = {};
  // Recetas
  const cp = contexto("productos.js", {});
  vm.runInContext(`insumosActivos = ${JSON.stringify(datos.insumos)};`, cp);
  const yogur = datos.insumos.find(i => i.nombre.startsWith("Yogur"));
  vm.runInContext(`crearFilaReceta(${yogur.id_insumo}, 1)`, cp);
  const fila = cp.elementos["lista-renglones-receta"].children[0];
  res.filaHtml = fila.innerHTML;
  // Cambiar a un insumo en ml actualiza la ayuda
  const sel = fila._hijos[".sel-insumo-receta"];
  sel.options = [{ dataset: { unidad: "ml" } }]; sel.selectedIndex = 0;
  for (const f of sel.oyentes.change || []) f();
  res.trasCambio = { tag: fila._hijos[".unidad-tag"].textContent, placeholder: fila._hijos[".inp-cant-receta"].placeholder,
                     ayuda: fila._hijos[".ayuda-cantidad"].textContent };
  // Recepción
  const cr = contexto("recepcion.js", { "/api/almacen/catalogos": datos.catalogoRecepcion });
  await vm.runInContext("cargarCatalogosRecepcion()", cr);
  res.recepcion = cr.elementos["rec-insumo"].innerHTML;
  // Mermas
  const cm = contexto("mermas.js", { "/api/almacen/lotes": datos.lotes, "/api/almacen/mermas": { mermas: [] } });
  await vm.runInContext("cargarDatosIniciales()", cm);
  res.mermas = cm.elementos["select-lote"].innerHTML;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
NODE = shutil.which("node")
if not NODE:
    print("== Node no está instalado: se omiten las pruebas del frontend")
else:
    print("== Selectores (Node)")
    datos = {"insumos": insumos["insumos"], "catalogoRecepcion": catalogo_recepcion, "lotes": lotes}
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(datos), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1500:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok("Yogur natural (envase de 150 g) · pza" in res["filaHtml"], "receta: «Yogur natural (envase de 150 g) · pza»")
        ok(all(f"{n} · {u}" in res["filaHtml"] for n, u in nombres.items()), "receta: todos los insumos con su unidad base")
        ok("Cantidad en pza por porción" in res["filaHtml"], "receta: ayuda «Cantidad en pza por porción»")
        ok(res["trasCambio"] == {"tag": "ml", "placeholder": "Cantidad en ml por porción", "ayuda": "Cantidad en ml por porción"},
           f"al elegir otro insumo la ayuda cambia a su unidad: {res['trasCambio']}")
        ok("Leche entera · ml" in res["recepcion"] and "Yogur natural (envase de 150 g) · pza" in res["recepcion"],
           "recepción: «Leche entera · ml»")
        ok("(Base:" not in res["recepcion"], "recepción: ya no usa el formato «(Base: …)»")
        ok("Leche entera · Lote L-1011 · cad." in res["mermas"] and "· saldo 8000 ml" in res["mermas"],
           "mermas: insumo, lote, caducidad y saldo con su unidad")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba de XSS en el semáforo de inventario (bug exploratorio 9).

semaforo.js insertaba nombre, categoría, código, unidad y etiquetas sin escaparHtml en las
tarjetas, los filtros y el modal de detalle. Ahora todo se escapa:
  - un insumo llamado '<img src=x onerror=...>' (y con categoría '<script>...') se muestra como
    texto: no queda ninguna etiqueta <img>/<script> ni atributo onerror en el HTML generado;
  - el color del semáforo (que se usa como clase CSS) solo puede ser verde/amarillo/rojo.
Se ejecuta semaforo.js real (con el escaparHtml real de menu.js) sobre los datos del API.

Uso (desde backend/):  python3 pruebas/prueba_xss_semaforo.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_xss_semaforo.db"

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

NOMBRE = '<img src=x onerror="window.__xss=1">'
CATEGORIA = "<script>window.__xss=2</script>"
r = c.post("/api/catalogos/insumos", headers=A, json={"nombre": NOMBRE, "categoria": CATEGORIA, "unidad_medida": "pza",
                                                      "unidad_compra": "pza", "factor_conversion": 1, "es_perecedero": False,
                                                      "minimo_reposicion": 5})
ok(r.status_code == 201, "alta de un insumo con nombre y categoría maliciosos")
datos = c.get("/api/inventario/semaforo", headers=A).json()
malo = next((p for p in datos["productos"] if p["nombre"] == NOMBRE), None)
ok(malo is not None and malo["categoria"] == CATEGORIA, "el API lo devuelve tal cual (se escapa al mostrarlo)")
# Además: un color fuera de la lista no debe colarse como clase
datos_mod = json.loads(json.dumps(datos))
for p in datos_mod["productos"]:
    if p["nombre"] == NOMBRE:
        p["semaforo"]["color"] = 'rojo" onmouseover="window.__xss=3'
        p["semaforo"]["etiqueta"] = "<b onclick=x>crítico</b>"

menu = (RAIZ / "frontend" / "js" / "menu.js").read_text(encoding="utf-8")
escapar = menu[menu.index("function escaparHtml"):menu.index("\n}\n", menu.index("function escaparHtml")) + 3]

NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argEscapar, argDatos, argId, raiz] = process.argv.slice(-4);
const elementos = {};
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: id.startsWith("filtro-") ? "todas" : "", style: {},
  classList: { add() {}, remove() {} }, addEventListener() {} };
const ctx = { console, setTimeout() {}, setInterval() {}, window: { addEventListener() {} },
  document: { addEventListener() {}, getElementById: el, querySelectorAll: () => [], visibilityState: "visible" },
  fetch: async () => ({ ok: true, status: 200, json: async () => JSON.parse(argDatos) }), API_BASE: "", abrirModal() {} };
vm.createContext(ctx);
vm.runInContext(argEscapar, ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/semaforo.js", "utf8"), ctx);
(async () => {
  await vm.runInContext("cargarInventario()", ctx);
  // con el filtro "todas" de categoría, el select de subcategoría se llena también
  vm.runInContext(`verDetalleProducto(${argId})`, ctx);
  console.log(JSON.stringify({
    tarjetas: el("grid-productos").innerHTML, categorias: el("filtro-categoria").innerHTML,
    subcategorias: el("filtro-subcategoria").innerHTML, modal: el("modal-prod-contenido").innerHTML,
    titulo: el("modal-prod-titulo").textContent }));
})().catch(e => { console.error(e); process.exit(1); });
"""


def sin_etiquetas_peligrosas(html):
    """Ninguna etiqueta real <img>, <script> o <b> ni atributos on...= fuera de texto escapado."""
    etiquetas = re.findall(r"<\s*(img|script|b)\b", html, flags=re.I)
    # el único on...= permitido es el botón propio de la tarjeta: onclick="verDetalleProducto(<número>)"
    propio = re.sub(r'onclick="verDetalleProducto\(\d+\)"', "", html)
    atributos = re.findall(r"<[^>]*\son(error|mouseover|click)\s*=", propio, flags=re.I)
    return not etiquetas and not atributos


if not NODE:
    print("== Node no está instalado: se omite la parte de semaforo.js")
else:
    print("== semaforo.js (real) con el insumo malicioso")
    salida = subprocess.run([NODE, "-e", SCRIPT, escapar, json.dumps(datos_mod), str(malo["id"]), str(RAIZ)],
                            capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok("&lt;img src=x onerror=&quot;window.__xss=1&quot;&gt;" in res["tarjetas"] and sin_etiquetas_peligrosas(res["tarjetas"]),
           "tarjetas: el nombre se ve como texto, sin <img> ni onerror")
        ok("prod-card gris" in res["tarjetas"] and "onmouseover" not in res["tarjetas"],
           "tarjetas: un color desconocido se vuelve «gris» y no inyecta atributos")
        ok("&lt;b onclick=x&gt;crítico&lt;/b&gt;" in res["tarjetas"], "tarjetas: la etiqueta del semáforo también se escapa")
        ok("&lt;script&gt;window.__xss=2&lt;/script&gt;" in res["categorias"] and sin_etiquetas_peligrosas(res["categorias"]),
           "filtro de categorías: la categoría se escapa (texto y value)")
        ok(sin_etiquetas_peligrosas(res["subcategorias"]) and "No perecederos" in res["subcategorias"],
           "filtro de subcategorías sin etiquetas")
        ok("&lt;script&gt;" in res["modal"] and sin_etiquetas_peligrosas(res["modal"]), "modal de detalle: categoría y etiqueta escapadas")
        ok(res["titulo"].startswith(NOMBRE), "el título del modal usa textContent (se ve el texto literal)")

fuente = (RAIZ / "frontend" / "js" / "semaforo.js").read_text(encoding="utf-8")
crudos = [m for m in re.findall(r"\$\{([^}]+)\}", fuente)
          if re.search(r"\b(p|prod|c|s)\.(nombre|categoria|subcategoria|codigo|unidad|semaforo\.etiqueta)\b|^\s*[cs]\s*$", m)
          and not m.strip().startswith(("esc(", "colorSeguro(", "Number("))]
ok(crudos == ["prod.nombre", "prod.codigo"], f"en semaforo.js solo el título (textContent) interpola sin escapar: {crudos}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

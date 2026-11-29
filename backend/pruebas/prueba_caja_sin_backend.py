"""
Prueba de: Caja sin datos simulados (Fase 0, punto 0.4).

Si el backend no responde, caja.js debe mostrar "No se pudo cargar el menú; verifica
que el sistema esté encendido", no dibujar productos inventados y no permitir cobrar.
Si se cae la conexión al cobrar, no se simula la venta y la comanda se conserva.

Uso (desde backend/):  python3 pruebas/prueba_caja_sin_backend.py
Requiere Node (si no está instalado, la prueba se omite y termina en 0).
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


print("== Estático: caja.js ya no trae catálogo ni venta simulada")
fuente = (RAIZ / "frontend" / "js" / "caja.js").read_text(encoding="utf-8")
ok("CATALOGO_RESPALDO" not in fuente, "no existe CATALOGO_RESPALDO")
ok("MODO LOCAL" not in fuente and "simulada" not in fuente.lower(), "no hay venta simulada sin backend")
ok("No se pudo cargar el menú; verifica que el sistema esté encendido" in fuente, "trae el mensaje de menú no disponible")

SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 1];
const elementos = {};
const el = id => elementos[id] = elementos[id] || { id, _html: "", get innerHTML() { return this._html; }, set innerHTML(v) { this._html = v; this.children = []; },
  textContent: "", value: "", style: {}, disabled: false, title: "", children: [], addEventListener() {}, appendChild(h) { this.children.push(h); } };
const ctx = {
  console, Intl, Date, URLSearchParams, setTimeout() {}, setInterval() {}, peticiones: [], alertas: [], elementos, modales: [],
  Headers: class { constructor(h) { this.h = Object.assign({}, h); } has(k) { return k in this.h; } set(k, v) { this.h[k] = v; } },
  localStorage: { getItem: () => JSON.stringify({ id_usuario: 2, token: "t", rol: "Cajero", nombre: "K" }), setItem() {}, removeItem() {} },
  alert: m => ctx.alertas.push(m),
  document: { addEventListener() {}, getElementById: el, querySelectorAll: () => [], querySelector: () => ({ checked: true, value: "Efectivo" }),
              createElement: t => ({ tag: t, innerHTML: "", disabled: false, addEventListener() {} }) },
};
ctx.window = { location: { protocol: "http:", hostname: "127.0.0.1", port: "8000", origin: "http://127.0.0.1:8000", pathname: "/caja.html", search: "", replace() {} },
               fetch: async (u, o = {}) => { ctx.peticiones.push({ url: u, metodo: o.method || "GET" }); throw new TypeError("Failed to fetch"); },
               addEventListener() {} };
ctx.window.window = ctx.window;
ctx.location = ctx.window.location;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/config.js", "utf8"), ctx);
vm.runInContext(`this.fetch = window.fetch;
  function escaparHtml(t) { return String(t); } function abrirModal(id) { modales.push(id); } function cerrarModal() {}
  function idUsuarioActual() { return 2; } function obtenerUsuario() { return { id_usuario: 2 }; }`, ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/caja.js", "utf8"), ctx);
(async () => {
  const res = {};
  await vm.runInContext("cargarProductos()", ctx);
  res.grid = elementos["productos-grid"].innerHTML;
  res.botones = elementos["productos-grid"].children.length;
  res.alerta = { display: elementos["alerta-stock"].style.display, texto: elementos["alerta-stock"].textContent };
  res.cobrarDeshabilitado = elementos["btn-abrir-cobro"].disabled;
  // Aunque se fuerce una comanda e intente cobrar, no se envía nada ni se simula
  vm.runInContext(`comanda = [{ id_producto: 1, nombre: "Latte", precio: 50, cantidad: 1 }];`, ctx);
  elementos["input-recibido"] = Object.assign(el("input-recibido"), { value: "50" });
  const postsAntes = ctx.peticiones.filter(p => p.metodo === "POST").length;
  await vm.runInContext("procesarVenta()", ctx);
  res.postsSinMenu = ctx.peticiones.filter(p => p.metodo === "POST").length - postsAntes;
  res.errorSinMenu = elementos["error-cobro"].textContent;
  // Menú cargado, pero la red se cae al cobrar: sin venta simulada y la comanda se conserva
  vm.runInContext(`menuCargado = true;`, ctx);
  await vm.runInContext("procesarVenta()", ctx);
  res.postsConMenu = ctx.peticiones.filter(p => p.metodo === "POST").length - postsAntes;
  res.errorRed = elementos["error-cobro"].textContent;
  res.comanda = vm.runInContext("comanda.length", ctx);
  res.alertas = ctx.alertas;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""

NODE = shutil.which("node")
if not NODE:
    print("== Node no está instalado: se omiten las pruebas del frontend")
else:
    print("== caja.js con el backend apagado (Node)")
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1500:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        msg = "No se pudo cargar el menú; verifica que el sistema esté encendido."
        ok(msg in res["grid"] and res["botones"] == 0, "la cuadrícula muestra el aviso y ningún producto inventado")
        ok(res["alerta"]["display"] == "block" and res["alerta"]["texto"] == msg, f"aviso visible: {res['alerta']['texto']}")
        ok(res["cobrarDeshabilitado"] is True, "el botón Cobrar queda deshabilitado")
        ok(res["postsSinMenu"] == 0 and res["errorSinMenu"] == msg, "sin menú no se intenta cobrar")
        ok(res["postsConMenu"] == 1 and "no se registró" in res["errorRed"], f"si la red falla al cobrar: {res['errorRed']}")
        ok(res["comanda"] == 1 and not res["alertas"], "no se simula la venta y la comanda se conserva")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

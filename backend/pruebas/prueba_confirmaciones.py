"""
Prueba de CP-NFUN-05 (RF 14): confirmación explícita Sí/No, con el mismo componente
(mostrarConfirmacion de menu.js), en: eliminar insumo, eliminar producto, cancelar venta,
devolver productos y desactivar usuario (desde el botón y desde Editar).

Cuando algo no se puede eliminar (tiene historial), el diálogo explica por qué y ofrece
"Desactivar" (RF 1 solo pide desactivar cuentas: no hay eliminación de usuarios).

Uso (desde backend/):  python3 pruebas/prueba_confirmaciones.py
Usa una base SQLite temporal; la parte del frontend necesita Node.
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_confirmaciones.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


JS = RAIZ / "frontend" / "js"
fuentes = {p.name: p.read_text(encoding="utf-8") for p in JS.glob("*.js")}

print("== Un solo componente de confirmación")
ok(len(re.findall(r"function mostrarConfirmacion\(", "".join(fuentes.values()))) == 1 and "function mostrarConfirmacion(" in fuentes["menu.js"],
   "mostrarConfirmacion se define una sola vez (menu.js)")
ok(not [n for n, t in fuentes.items() if re.search(r"(?<![\w.])confirm\(", t) or "window.confirm" in t],
   "ninguna pantalla usa confirm() del navegador")
m = fuentes["menu.js"]
ok(all(k in m for k in ("textoCancelar", "soloInformar", "m1-nota")), "el diálogo admite texto del botón No, nota y modo solo informativo")


def funcion(nombre_archivo, nombre):
    t = fuentes[nombre_archivo]
    i = t.index(f"function {nombre}(")
    j = t.find("\nfunction ", i + 1)
    return t[i: j if j > 0 else len(t)]


ACCIONES = [
    ("insumos.js", "confirmarEliminarInsumo", "eliminar insumo"),
    ("productos.js", "confirmarEliminarProducto", "eliminar producto"),
    ("historial_ventas.js", "pedirConfirmacion", "cancelar venta"),
    ("historial_ventas.js", "pedirConfirmacionDevolucion", "devolver productos"),
    ("usuarios.js", "alternarEstadoUsuario", "desactivar usuario"),
]
for archivo, nombre, accion in ACCIONES:
    cuerpo = funcion(archivo, nombre)
    usa = "mostrarConfirmacion(" in cuerpo or "explicarNoEliminar" in cuerpo
    ok(usa, f"{accion}: {archivo} · {nombre}() usa el diálogo Sí/No")
ok("mostrarConfirmacion(" in fuentes["usuarios.js"].split('addEventListener("submit"')[1], "desactivar desde Editar usuario también confirma")

print("== Backend")
seed.poblar_base(con_ventas=True)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
insumos = {i["nombre"]: i for i in c.get("/api/catalogos/insumos", headers=A).json()["insumos"]}
productos = {p["nombre"]: p for p in c.get("/api/catalogos/productos", headers=A).json()["productos"]}
leche, panque = insumos["Leche entera"], productos["Panqué de mantequilla"]
ok(leche["mensaje_no_eliminar"].startswith("Este insumo se usa en 3 productos activos: Capuchino, Frappé, Latte. Primero desactiva"),
   f"insumo de productos activos: «{leche['mensaje_no_eliminar']}»")
ok(insumos["Arroz a granel"]["mensaje_no_eliminar"].endswith("puedes desactivarlo."),
   f"insumo con historial sin productos activos: «{insumos['Arroz a granel']['mensaje_no_eliminar']}»")
ok(panque["mensaje_no_eliminar"] == "Este producto tiene historial (3 ventas); puedes desactivarlo para quitarlo de Caja.",
   f"producto: «{panque['mensaje_no_eliminar']}»")
r = c.delete(f"/api/catalogos/insumos/{insumos['Arroz a granel']['id_insumo']}", headers=A)
ok(r.status_code == 409 and "Desactivar" in r.json()["detail"], "el backend también rechaza el DELETE con historial (409 que sugiere Desactivar)")
rutas = c.get("/openapi.json", headers=A).json()["paths"]
ok(not any("delete" in metodos for ruta, metodos in rutas.items() if ruta.startswith("/api/admin/usuarios")),
   "no existe eliminación de usuarios (RF 1 solo pide desactivar)")

# ---------------------------------------------------------------- Node
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argDatos, raiz] = process.argv.slice(-2);
const datos = JSON.parse(argDatos);
function contexto(pagina, respuestas) {
  const elementos = {}, oyentes = {};
  const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: "", style: {}, className: "", required: false,
    addEventListener(t, f) { (oyentes[id + ":" + t] = oyentes[id + ":" + t] || []).push(f); }, reset() {} };
  const ctx = { console, URLSearchParams, setTimeout() {}, peticiones: [], confirmaciones: [], elementos, oyentes,
    document: { addEventListener(t, f) { if (t === "DOMContentLoaded") ctx.alCargar = f; }, getElementById: el, querySelectorAll: () => [] },
    window: { location: { search: "" } },
    fetch: async (u, o = {}) => {
      ctx.peticiones.push({ url: u, metodo: o.method || "GET", cuerpo: o.body ? JSON.parse(o.body) : null });
      const k = Object.keys(respuestas).find(r => r === (o.method || "GET") + " " + u);
      const [status, cuerpo] = respuestas[k] || [200, { mensaje: "ok" }];
      return { ok: status < 400, status, json: async () => cuerpo };
    },
    API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => (d && d.detail) || r,
    mensajeExcepcion: (e, r) => (e && e.message) || r, obtenerUsuario: () => ({ id_usuario: 1, rol: "Administrador" }),
    abrirModal() {}, cerrarModal() {}, cumplePoliticaContrasena: () => true, MENSAJE_POLITICA_CONTRASENA: "" };
  ctx.mostrarConfirmacion = o => ctx.confirmaciones.push(o);
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(raiz + "/frontend/js/" + pagina, "utf8"), ctx);
  return ctx;
}
(async () => {
  const res = {};
  // Productos: con ventas -> explica y ofrece Desactivar; inactivo con ventas -> solo informa
  const cp = contexto("productos.js", { "GET /api/catalogos/productos": [200, datos.productos], "GET /api/catalogos/insumos?incluir_inactivos=false": [200, { insumos: [] }] });
  await vm.runInContext("cargarProductosEInsumos()", cp);
  vm.runInContext(`confirmarEliminarProducto(${datos.panque.id_producto})`, cp);
  const e = cp.confirmaciones[0];
  res.producto = { titulo: e.titulo, mensaje: e.mensaje, textoConfirmar: e.textoConfirmar, soloInformar: !!e.soloInformar };
  await e.onConfirmar();
  res.producto.peticion = cp.peticiones.filter(p => p.metodo !== "GET").map(p => [p.metodo, p.url, p.cuerpo]);
  vm.runInContext(`listaProductos.find(p => p.id_producto === ${datos.panque.id_producto}).estado = "inactivo"; confirmarEliminarProducto(${datos.panque.id_producto})`, cp);
  const e2 = cp.confirmaciones[1];
  res.productoInactivo = { soloInformar: !!e2.soloInformar, textoCancelar: e2.textoCancelar };
  // Usuarios: desactivar desde Editar confirma antes del PUT
  const cu = contexto("usuarios.js", { "GET /api/admin/usuarios": [200, datos.usuarios] });
  await cu.alCargar();
  const cajero = datos.usuarios.usuarios.find(u => u.rol === "Cajero");
  cu.document.getElementById("usr-id").value = String(cajero.id_usuario);
  cu.document.getElementById("usr-nombre").value = cajero.nombre_usuario;
  cu.document.getElementById("usr-correo").value = cajero.correo;
  cu.document.getElementById("usr-rol").value = "Cajero";
  cu.document.getElementById("usr-pass").value = "";
  cu.document.getElementById("usr-estado").value = "Inactivo";
  await Promise.all(cu.oyentes["form-usuario:submit"].map(f => f({ preventDefault() {} })));
  res.usuario = { confirmaciones: cu.confirmaciones.length, putAntes: cu.peticiones.filter(p => p.metodo === "PUT").length,
                  titulo: cu.confirmaciones[0] && cu.confirmaciones[0].titulo };
  await cu.confirmaciones[0].onConfirmar();
  const put = cu.peticiones.find(p => p.metodo === "PUT");
  res.usuario.put = put && [put.url, put.cuerpo.estado];
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
NODE = shutil.which("node")
if not NODE:
    print("== Node no está instalado: se omiten las pruebas del frontend")
else:
    print("== Frontend (Node)")
    datos = {"productos": {"productos": list(productos.values())}, "panque": panque,
             "usuarios": c.get("/api/admin/usuarios", headers=A).json()}
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(datos), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1500:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        p = res["producto"]
        ok(p["titulo"] == "No se puede eliminar «Panqué de mantequilla»" and p["mensaje"] == panque["mensaje_no_eliminar"]
           and p["textoConfirmar"] == "Desactivar" and not p["soloInformar"], f"producto con ventas: explica y ofrece Desactivar: {p}")
        ok(p["peticion"] == [["PATCH", f"/api/catalogos/productos/{panque['id_producto']}/estado", {"estado": "inactivo"}]],
           f"«Desactivar» manda PATCH, nunca DELETE: {p['peticion']}")
        ok(res["productoInactivo"]["soloInformar"] and res["productoInactivo"]["textoCancelar"] == "Entendido",
           "si ya está inactivo, el diálogo solo informa")
        u = res["usuario"]
        ok(u["confirmaciones"] == 1 and u["putAntes"] == 0 and u["titulo"] == "Desactivar cuenta",
           "Editar usuario -> Inactivo pide confirmación antes de guardar")
        ok(u["put"] and u["put"][1] == "Inactivo", f"al confirmar se guarda: {u['put']}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

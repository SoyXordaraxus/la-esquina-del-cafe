"""
Prueba de la protección de Administradores en Usuarios (bug exploratorio 6).

  - Un Administrador no puede desactivarse ni quitarse el rol a sí mismo (400 con mensaje claro).
  - Nunca puede quedar 0 Administradores activos (400), aunque lo intente otra cuenta.
  - Con dos Administradores, uno sí puede desactivar o cambiar al otro.
  - usuarios.js lo bloquea también: Desactivar deshabilitado con motivo en tu cuenta, rol y
    estado fijos al editarte, y validación antes de enviar.
  - Flujo del formulario (Node, con la política real de config.js): contraseña con símbolo ->
    mensaje y no se envía; al quitar el símbolo -> se guarda.

Uso (desde backend/):  python3 pruebas/prueba_usuarios_admin.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_usuarios_admin.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Usuario  # noqa: E402
from services import usuario_service  # noqa: E402
from services.errores import DatosInvalidos  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)


def token(usuario, clave):
    return {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': usuario, 'contrasena': clave}).json()['token']}"}


A = token("admin@esquinadelcafe.mx", "admin123")
usuarios = {u["nombre_usuario"]: u for u in c.get("/api/admin/usuarios", headers=A).json()["usuarios"]}
ADMIN = usuarios["Andres Mosso"]
CAJERO = usuarios["Osvaldo Vazquez"]


def editar(cab, u, **cambios):
    cuerpo = {"nombre_usuario": u["nombre_usuario"], "correo": u.get("correo"), "rol": u["rol"], "estado": u["estado"], **cambios}
    return c.put(f"/api/admin/usuarios/{u['id_usuario']}", headers=cab, json=cuerpo)


def estado_bd(id_usuario):
    with SessionLocal() as db:
        u = db.get(Usuario, id_usuario)
        return u.rol, u.estado


print("== Un Administrador no puede desactivarse ni quitarse el rol")
r = editar(A, ADMIN, estado="Inactivo")
ok(r.status_code == 400 and r.json()["detail"] == "No puedes desactivar tu propia cuenta. Pide a otro Administrador que lo haga.",
   f"desactivarse -> 400: {r.json().get('detail')}")
r = editar(A, ADMIN, rol="Cajero")
ok(r.status_code == 400 and r.json()["detail"] == "No puedes quitarte el rol de Administrador. Pide a otro Administrador que lo haga.",
   f"quitarse el rol -> 400: {r.json().get('detail')}")
ok(estado_bd(ADMIN["id_usuario"]) == ("Administrador", "Activo"), "la cuenta sigue Administrador y Activa")
r = editar(A, ADMIN, nombre_usuario="Andres Mosso", correo="andres@esquinadelcafe.mx")
ok(r.status_code == 200, "sí puede editar sus otros datos (correo)")

print("== Con dos Administradores, uno puede desactivar o cambiar al otro")
r = c.post("/api/admin/usuarios", headers=A, json={"nombre_usuario": "Admin Dos", "contrasena": "Cafe2026", "rol": "Administrador"})
ok(r.status_code == 201, "alta de «Admin Dos»")
A2 = token("Admin Dos", "Cafe2026")
usuarios = {u["nombre_usuario"]: u for u in c.get("/api/admin/usuarios", headers=A).json()["usuarios"]}
DOS = usuarios["Admin Dos"]
r = editar(A, DOS, rol="Cajero")
ok(r.status_code == 200 and estado_bd(DOS["id_usuario"])[0] == "Cajero", "Andres cambia a «Admin Dos» a Cajero")
r = editar(A, dict(DOS, rol="Cajero"), rol="Administrador")
ok(r.status_code == 200, "y lo regresa a Administrador")
r = editar(A2, dict(usuarios["Andres Mosso"]), estado="Inactivo")
ok(r.status_code == 200 and estado_bd(ADMIN["id_usuario"])[1] == "Inactivo", "«Admin Dos» desactiva a Andres (queda él)")

print("== Nunca 0 Administradores activos")
r = editar(A2, DOS, estado="Inactivo")
ok(r.status_code == 400 and "propia cuenta" in r.json()["detail"], "«Admin Dos» (único activo) no puede desactivarse")
with SessionLocal() as db:
    try:
        usuario_service.editar_usuario(db, CAJERO["id_usuario"], DOS["id_usuario"], "Admin Dos", None, None, "Cajero", "Activo")
        ok(False, "quitarle el rol al único Administrador activo desde otra cuenta -> 400")
    except DatosInvalidos as e:
        ok(e.codigo == 400 and "único Administrador activo" in e.mensaje, f"desde otra cuenta -> 400: {e.mensaje}")
    try:
        usuario_service.editar_usuario(db, CAJERO["id_usuario"], DOS["id_usuario"], "Admin Dos", None, None, "Administrador", "Inactivo")
        ok(False, "desactivar al único Administrador activo desde otra cuenta -> 400")
    except DatosInvalidos as e:
        ok("debe quedar al menos uno" in e.mensaje, "desactivarlo tampoco")
ok(estado_bd(DOS["id_usuario"]) == ("Administrador", "Activo"), "«Admin Dos» sigue Administrador activo")
r = editar(A2, dict(usuarios["Andres Mosso"], estado="Inactivo"), estado="Activo")
ok(r.status_code == 200, "reactivar a Andres funciona")

# ---------------------------------------------------------------- frontend
config = (RAIZ / "frontend" / "js" / "config.js").read_text(encoding="utf-8")
politica = config[config.index("// RF 1.1: misma política"):]
politica = politica[:politica.index("\n}\n") + 3]
usuarios_lista = c.get("/api/admin/usuarios", headers=A).json()

NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argPolitica, argUsuarios, argYo, raiz] = process.argv.slice(-4);
const elementos = {}, oyentes = {}, peticiones = [], confirmaciones = [], cerrados = [];
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: "", style: {}, className: "", disabled: false, required: false,
  addEventListener(t, f) { (oyentes[id + ":" + t] = oyentes[id + ":" + t] || []).push(f); }, reset() { this.value = ""; } };
const ctx = { console, setTimeout() {}, URLSearchParams, window: { location: { search: "" } },
  document: { addEventListener(t, f) { if (t === "DOMContentLoaded") ctx.alCargar = f; }, getElementById: el },
  fetch: async (u, o = {}) => { peticiones.push({ metodo: o.method || "GET", url: u, cuerpo: o.body ? JSON.parse(o.body) : null });
    if ((o.method || "GET") === "GET") return { ok: true, status: 200, json: async () => JSON.parse(argUsuarios) };
    return { ok: true, status: 201, json: async () => ({ mensaje: "Usuario creado correctamente." }) }; },
  API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => (d && d.detail) || r,
  mensajeExcepcion: (e, r) => (e && e.message) || r, obtenerUsuario: () => JSON.parse(argYo),
  abrirModal() {}, cerrarModal: id => cerrados.push(id), mostrarConfirmacion: o => confirmaciones.push(o) };
vm.createContext(ctx);
vm.runInContext(argPolitica, ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/usuarios.js", "utf8"), ctx);
(async () => {
  await ctx.alCargar();
  const lista = JSON.parse(argUsuarios).usuarios, yo = JSON.parse(argYo);
  const res = {};
  const filas = el("tabla-usuarios").innerHTML.split("<tr>");
  const fila = n => filas.find(f => f.includes(`<strong>${n}</strong>`)) || "";
  res.filaYo = fila(yo.nombre_usuario);
  res.filaOtro = fila("Osvaldo Vazquez");
  // Desactivar mi cuenta desde la tabla: aviso y sin confirmación ni PUT
  vm.runInContext(`alternarEstadoUsuario(${yo.id_usuario})`, ctx);
  res.alternarYo = { confirmaciones: confirmaciones.length, msg: el("msg-usuarios").textContent, puts: peticiones.filter(p => p.metodo === "PUT").length };
  // Editar mi cuenta: rol y estado deshabilitados
  vm.runInContext(`abrirEditarUsuario(${yo.id_usuario})`, ctx);
  res.editarYo = { rol: el("usr-rol").disabled, estado: el("usr-estado").disabled, aviso: el("usr-aviso-propia").style.display };
  // Aunque alguien quite el disabled y cambie el rol, la validación lo detiene
  el("usr-rol").value = "Cajero";
  const enviar = () => Promise.all(oyentes["form-usuario:submit"].map(f => f({ preventDefault() {} })));
  await enviar();
  res.rolForzado = { error: el("error-modal-usr").textContent, puts: peticiones.filter(p => p.metodo === "PUT").length };
  // Editar a otro: rol y estado habilitados
  vm.runInContext(`abrirEditarUsuario(${lista.find(u => u.nombre_usuario === "Osvaldo Vazquez").id_usuario})`, ctx);
  res.editarOtro = { rol: el("usr-rol").disabled, estado: el("usr-estado").disabled };
  // Flujo de alta: contraseña con símbolo -> mensaje y no se envía; sin símbolo -> se guarda
  vm.runInContext("abrirNuevoUsuario()", ctx);
  el("usr-nombre").value = "Nueva Cajera"; el("usr-correo").value = ""; el("usr-rol").value = "Cajero";
  el("usr-pass").value = "Cafe#2026"; el("usr-estado").value = "";
  await enviar();
  res.conSimbolo = { error: el("error-modal-usr").textContent, visible: el("error-modal-usr").style.display, posts: peticiones.filter(p => p.metodo === "POST").length };
  el("usr-pass").value = "Cafe2026";
  await enviar();
  const post = peticiones.find(p => p.metodo === "POST");
  res.sinSimbolo = { post: post && post.cuerpo, errorOculto: el("error-modal-usr").style.display, cerrado: cerrados.includes("modal-usuario"),
                     msg: el("msg-usuarios").textContent };
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("== Node no está instalado: se omite la parte de usuarios.js")
else:
    print("== Frontend (Node): usuarios.js")
    yo = next(u for u in usuarios_lista["usuarios"] if u["nombre_usuario"] == "Admin Dos")
    salida = subprocess.run([NODE, "-e", SCRIPT, politica, json.dumps(usuarios_lista), json.dumps(yo), str(RAIZ)],
                            capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok("(tu cuenta)" in res["filaYo"] and 'title="No puedes desactivar tu propia cuenta.' in res["filaYo"] and re.search(r"disabled title=\"[^\"]+\">Desactivar", res["filaYo"]),
           "tu fila: «(tu cuenta)» y Desactivar deshabilitado con el motivo")
        ok("disabled" not in res["filaOtro"] and "alternarEstadoUsuario(" in res["filaOtro"], "la fila de otra cuenta sí permite Desactivar")
        a = res["alternarYo"]
        ok(a["confirmaciones"] == 0 and a["puts"] == 0 and a["msg"].startswith("No puedes desactivar tu propia cuenta"),
           f"desactivar tu cuenta: aviso sin confirmación ni envío ({a['msg']})")
        ok(res["editarYo"]["rol"] and res["editarYo"]["estado"] and res["editarYo"]["aviso"] == "",
           "editar tu cuenta: rol y estado deshabilitados, con aviso")
        ok(res["rolForzado"]["puts"] == 0 and res["rolForzado"]["error"].startswith("No puedes quitarte el rol"),
           f"rol forzado a Cajero en tu cuenta: no se envía ({res['rolForzado']['error']})")
        ok(not res["editarOtro"]["rol"] and not res["editarOtro"]["estado"], "editar a otra cuenta: rol y estado habilitados")
        cs = res["conSimbolo"]
        ok(cs["posts"] == 0 and cs["visible"] == "block" and "solo letras y números" in cs["error"],
           f"contraseña «Cafe#2026»: mensaje de la política y no se envía ({cs['error'][:60]}…)")
        ss = res["sinSimbolo"]
        ok(ss["post"] and ss["post"]["contrasena"] == "Cafe2026" and ss["post"]["nombre_usuario"] == "Nueva Cajera" and ss["cerrado"]
           and ss["errorOculto"] == "none" and ss["msg"] == "Usuario creado correctamente.",
           f"al quitar el símbolo se guarda: POST {ss['post'] and ss['post']['nombre_usuario']}, modal cerrado, «{ss['msg']}»")

print("== El backend acepta el mismo flujo")
r = c.post("/api/admin/usuarios", headers=A2, json={"nombre_usuario": "Nueva Cajera", "contrasena": "Cafe#2026", "rol": "Cajero"})
ok(r.status_code == 400 and "solo letras y números" in r.json()["detail"], "con símbolo -> 400 con la política")
r = c.post("/api/admin/usuarios", headers=A2, json={"nombre_usuario": "Nueva Cajera", "contrasena": "Cafe2026", "rol": "Cajero"})
ok(r.status_code == 201, "sin símbolo -> 201")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

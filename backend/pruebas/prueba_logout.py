"""
Prueba de cierre de sesión e invalidación de tokens (CP-FUN-20).

  - POST /api/auth/logout invalida el token actual: después responde 401.
  - Cambiar la contraseña (edición del Administrador o recuperación con código maestro)
    invalida las sesiones abiertas antes.
  - menu.js llama a /api/auth/logout con el token al cerrar sesión (Node).
  - La migración agrega usuario.version_sesion a una base existente.

Uso (desde backend/):  python3 pruebas/prueba_logout.py
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_logout.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora  # noqa: E402
from services.usuario_service import CODIGO_MAESTRO_RECUPERACION  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
c = TestClient(app)


def login(usuario, contrasena):
    r = c.post("/api/auth/login", json={"usuario": usuario, "contrasena": contrasena})
    return r.json().get("token") if r.status_code == 200 else None


def H(token):
    return {"Authorization": f"Bearer {token}"}


ADMIN = ("admin@esquinadelcafe.mx", "admin123")
CAJERO = ("Osvaldo Vazquez", "cajero123")

print("== CP-FUN-20: cerrar sesión invalida el token")
t = login(*CAJERO)
ok(c.get("/api/almacen/lotes", headers=H(t)).status_code == 200, "con sesión abierta la ruta responde 200")
r = c.post("/api/auth/logout", headers=H(t))
ok(r.status_code == 200, f"POST /api/auth/logout -> {r.status_code}")
r = c.get("/api/almacen/lotes", headers=H(t))
ok(r.status_code == 401, f"el token anterior tras logout -> {r.status_code}: {r.json().get('detail')}")
ok(c.get(f"/api/almacen/lotes?token={t}").status_code == 401, "tampoco sirve por ?token= (descargas)")
ok(c.post("/api/auth/logout", headers=H(t)).status_code == 401, "un segundo logout con el mismo token -> 401")
ok(c.post("/api/auth/logout").status_code == 401, "logout sin token -> 401")
t2 = login(*CAJERO)
ok(t2 and c.get("/api/almacen/lotes", headers=H(t2)).status_code == 200, "un nuevo login funciona")
with SessionLocal() as db:
    ok(db.query(Bitacora).filter(Bitacora.accion == "SESION_CERRADA").count() == 1, "bitácora registra SESION_CERRADA")

print("== Cambiar la contraseña (edición del Administrador) invalida las sesiones anteriores")
ta = login(*ADMIN)
tc = login(*CAJERO)
usuarios = c.get("/api/admin/usuarios", headers=H(ta)).json()["usuarios"]
osv = next(u for u in usuarios if u["nombre_usuario"] == "Osvaldo Vazquez")
datos = {"nombre_usuario": osv["nombre_usuario"], "correo": osv["correo"], "rol": osv["rol"], "estado": "Activo"}
r = c.put(f"/api/admin/usuarios/{osv['id_usuario']}", headers=H(ta), json=datos)
ok(r.status_code == 200, "editar sin cambiar la contraseña")
ok(c.get("/api/almacen/lotes", headers=H(tc)).status_code == 200, "editar sin contraseña no cierra la sesión del cajero")
r = c.put(f"/api/admin/usuarios/{osv['id_usuario']}", headers=H(ta), json={**datos, "contrasena": "Cajero2027"})
ok(r.status_code == 200, "editar con contraseña nueva")
ok(c.get("/api/almacen/lotes", headers=H(tc)).status_code == 401, "la sesión anterior del cajero -> 401")
ok(c.get("/api/admin/usuarios", headers=H(ta)).status_code == 200, "la sesión del Administrador que editó sigue abierta")
tc = login("Osvaldo Vazquez", "Cajero2027")
ok(tc and c.get("/api/almacen/lotes", headers=H(tc)).status_code == 200, "login con la contraseña nueva funciona")

print("== Recuperar la contraseña con código maestro invalida las sesiones anteriores")
r = c.post("/api/auth/recuperar", json={"usuario": "Osvaldo Vazquez", "codigo_maestro": CODIGO_MAESTRO_RECUPERACION,
                                        "nueva_contrasena": "Cajero2028"})
ok(r.status_code == 200, f"recuperación -> {r.status_code}")
ok(c.get("/api/almacen/lotes", headers=H(tc)).status_code == 401, "la sesión anterior del cajero -> 401")
r = c.post("/api/auth/recuperar", json={"usuario": "Osvaldo Vazquez", "codigo_maestro": "MALO", "nueva_contrasena": "Cajero2029"})
ok(r.status_code == 403, "una recuperación fallida no cambia nada")
tc = login("Osvaldo Vazquez", "Cajero2028")
ok(tc and c.get("/api/almacen/lotes", headers=H(tc)).status_code == 200, "login con la contraseña recuperada funciona")

print("== Migración: base existente sin usuario.version_sesion")
carpeta = tempfile.mkdtemp()
vieja = Path(carpeta) / "vieja.db"
con = sqlite3.connect(vieja)
con.executescript("""
CREATE TABLE usuario (id_usuario INTEGER PRIMARY KEY AUTOINCREMENT, nombre_usuario VARCHAR(50) NOT NULL UNIQUE,
  correo VARCHAR(50) UNIQUE, contrasena VARCHAR(100) NOT NULL, rol VARCHAR(30) NOT NULL, estado VARCHAR(20) DEFAULT 'Activo',
  fecha_registro TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
INSERT INTO usuario (nombre_usuario, contrasena, rol) VALUES ('viejo', 'x', 'Cajero');
""")
con.commit()
con.close()
codigo = ("import sys; sys.path.insert(0, '.'); from sqlalchemy import create_engine; "
          "from migraciones import aplicar_migraciones; aplicar_migraciones(create_engine(sys.argv[1]))")
r = subprocess.run([sys.executable, "-c", codigo, f"sqlite:///{vieja}"], cwd=str(RAIZ / "backend"), capture_output=True, text=True)
con = sqlite3.connect(vieja)
cols = [f[1] for f in con.execute("PRAGMA table_info(usuario)")]
valor = con.execute("SELECT version_sesion FROM usuario").fetchone() if "version_sesion" in cols else None
con.close()
ok("version_sesion" in cols and valor == (0,), f"columna agregada con valor 0 ({r.stderr.strip()[-200:]})")

NODE = shutil.which("node")
if not NODE:
    print("== Node no está instalado: se omite la prueba de menu.js")
else:
    print("== menu.js: cerrarSesion llama a POST /api/auth/logout con el token")
    script = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 1];
const almacen = { usuario: JSON.stringify({ id_usuario: 1, token: "tok-123", rol: "Cajero", nombre: "C" }) };
const peticiones = [], reemplazos = [];
const ctx = {
  console, Intl, Date, URLSearchParams,
  Headers: class { constructor(h) { this.h = Object.assign({}, h); } has(k) { return k in this.h; } set(k, v) { this.h[k] = v; } },
  localStorage: { getItem: k => almacen[k] ?? null, setItem: (k, v) => almacen[k] = v, removeItem: k => delete almacen[k] },
  document: { addEventListener() {}, querySelector() { return null; }, getElementById() { return null; }, head: { appendChild() {} }, body: { classList: { add() {}, remove() {} } } },
  setInterval() {},
};
ctx.window = { location: { protocol: "http:", hostname: "127.0.0.1", port: "8000", origin: "http://127.0.0.1:8000",
                           pathname: "/caja.html", replace: u => reemplazos.push(u) },
               fetch: async (u, o) => { peticiones.push({ u, o }); return { status: 200 }; },
               addEventListener() {} };
ctx.window.window = ctx.window; ctx.location = ctx.window.location; ctx.addEventListener = ctx.window.addEventListener;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/config.js", "utf8"), ctx);
vm.runInContext("this.fetch = window.fetch;", ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/menu.js", "utf8") + "\ncerrarSesion();", ctx);
setTimeout(() => {
  const p = peticiones.find(x => x.u.endsWith("/api/auth/logout")) || null;
  const h = p ? (p.o.headers.h || p.o.headers) : {};
  console.log(JSON.stringify({ url: p && p.u, metodo: p && p.o.method, keepalive: p && p.o.keepalive,
                               auth: h.Authorization || null, sesion: almacen.usuario ?? null, reemplazos }));
}, 20);
"""
    salida = subprocess.run([NODE, "-e", script, str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-500:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["url"] == "http://127.0.0.1:8000/api/auth/logout" and res["metodo"] == "POST", f"llama a POST /api/auth/logout: {res['url']}")
        ok(res["auth"] == "Bearer tok-123", f"con el token de la sesión: {res['auth']}")
        ok(res["keepalive"] is True, "keepalive (se completa aunque la página navegue)")
        ok(res["sesion"] is None and res["reemplazos"][:1] == ["login.html"], "borra la sesión local y va a login.html")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

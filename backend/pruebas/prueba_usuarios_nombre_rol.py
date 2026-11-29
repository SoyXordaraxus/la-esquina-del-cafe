"""
Prueba: nombre de usuario sin «@» y rol válido (bug exploratorio 15).

El login acepta usuario O correo; un nombre de usuario igual al correo de otra cuenta (o con
forma de correo) volvía ambiguo el inicio de sesión. Y cualquier rol desconocido se guardaba
como Cajero sin avisar. Ahora:
  - nombre_usuario con «@» -> 400 (incluido el correo de otra cuenta);
  - correo igual al nombre de usuario de otra cuenta -> 409;
  - una cuenta antigua con «@» en el nombre puede conservarlo al editarse;
  - rol distinto de Administrador/Cajero -> 400 (sin distinguir mayúsculas: "cajero" vale);
  - usuarios.js aplica las mismas reglas antes de enviar.

Uso (desde backend/):  python3 pruebas/prueba_usuarios_nombre_rol.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_usuarios_nombre_rol.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Usuario  # noqa: E402
from services.contrasenas import hashear  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
API = "/api/admin/usuarios"


def alta(nombre, rol="Cajero", correo=None):
    return c.post(API, headers=A, json={"nombre_usuario": nombre, "correo": correo, "contrasena": "Cafe2026", "rol": rol})


def usuarios():
    return {u["nombre_usuario"]: u for u in c.get(API, headers=A).json()["usuarios"]}


print("== Nombre de usuario sin «@»")
r = alta("osvaldo@esquinadelcafe.mx")
ok(r.status_code == 400 and "no puede contener «@»" in r.json()["detail"], f"igual al correo de otra cuenta -> 400: {r.json().get('detail')}")
r = alta("juan@")
ok(r.status_code == 400 and "«@»" in r.json()["detail"], "con «@» -> 400")
ok("osvaldo@esquinadelcafe.mx" not in usuarios() and "juan@" not in usuarios(), "no se creó ninguna de las dos")
r = c.post("/api/auth/login", json={"usuario": "osvaldo@esquinadelcafe.mx", "contrasena": "cajero123"})
ok(r.status_code == 200 and r.json()["nombre_usuario"] == "Osvaldo Vazquez", "el login con ese correo sigue siendo inequívoco")

print("== Correo igual al nombre de usuario de otra cuenta")
with SessionLocal() as db:   # cuenta antigua, creada antes de esta regla
    db.add(Usuario(nombre_usuario="ana@cafe.mx", correo=None, contrasena=hashear("Cafe2026"), rol="Cajero", estado="Activo"))
    db.commit()
r = alta("Ana Nueva", correo="ana@cafe.mx")
ok(r.status_code == 409 and "nombre de usuario de otra cuenta" in r.json()["detail"], f"-> 409: {r.json().get('detail')}")
antigua = usuarios()["ana@cafe.mx"]
r = c.put(f"{API}/{antigua['id_usuario']}", headers=A, json={"nombre_usuario": "ana@cafe.mx", "correo": None, "rol": "Cajero", "estado": "Activo"})
ok(r.status_code == 200, "la cuenta antigua puede editarse conservando su nombre con «@»")
r = c.put(f"{API}/{antigua['id_usuario']}", headers=A, json={"nombre_usuario": "ana@otro.mx", "correo": None, "rol": "Cajero", "estado": "Activo"})
ok(r.status_code == 400, "pero no cambiarlo por otro con «@»")

print("== Rol: solo Administrador o Cajero")
for malo in ("Gerente", "", "Admin", "Barista", "administrador; drop"):
    r = alta(f"Prueba {malo or 'vacio'}"[:40], rol=malo)
    ok(r.status_code == 400 and r.json()["detail"] == "El rol debe ser Administrador o Cajero.", f"rol «{malo}» -> 400")
r = alta("Cajera Minusculas", rol="cajero")
ok(r.status_code == 201 and usuarios()["Cajera Minusculas"]["rol"] == "Cajero", "«cajero» -> 201, se guarda «Cajero»")
r = alta("Admin Mayusculas", rol=" ADMINISTRADOR ")
ok(r.status_code == 201 and usuarios()["Admin Mayusculas"]["rol"] == "Administrador", "« ADMINISTRADOR » -> 201, se guarda «Administrador»")
caj = usuarios()["Cajera Minusculas"]
r = c.put(f"{API}/{caj['id_usuario']}", headers=A, json={"nombre_usuario": caj["nombre_usuario"], "correo": None, "rol": "Gerente", "estado": "Activo"})
ok(r.status_code == 400, "editar con rol «Gerente» -> 400")
with SessionLocal() as db:
    ok(db.scalar(select(Usuario.rol).where(Usuario.id_usuario == caj["id_usuario"])) == "Cajero", "el rol no cambió")

print("== usuarios.js")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argLista, raiz] = process.argv.slice(-2);
const ctx = { console, setTimeout() {}, API_BASE: "", document: { addEventListener() {}, getElementById: () => ({ style: {} }) },
  obtenerUsuario: () => ({ id_usuario: 1 }), cumplePoliticaContrasena: () => true, MENSAJE_POLITICA_CONTRASENA: "" };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/usuarios.js", "utf8"), ctx);
vm.runInContext(`listaUsuarios = ${argLista};`, ctx);
const v = (p, id) => vm.runInContext(`validarFormularioUsuario(${JSON.stringify(p)}, ${JSON.stringify(id || "")})`, ctx);
const antigua = JSON.parse(argLista).find(u => u.nombre_usuario === "ana@cafe.mx");
console.log(JSON.stringify({
  arroba: v({ nombre_usuario: "pepe@cafe.mx", correo: "", rol: "Cajero", contrasena: "Cafe2026", estado: "Activo" }),
  rol: v({ nombre_usuario: "Pepe", correo: "", rol: "Gerente", contrasena: "Cafe2026", estado: "Activo" }),
  bien: v({ nombre_usuario: "Pepe", correo: "", rol: "Cajero", contrasena: "Cafe2026", estado: "Activo" }),
  antigua: v({ nombre_usuario: "ana@cafe.mx", correo: "", rol: "Cajero", contrasena: "", estado: "Activo" }, antigua.id_usuario),
}));
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de usuarios.js)")
else:
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(list(usuarios().values())), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["arroba"] and "«@»" in res["arroba"], f"nombre con «@»: «{res['arroba']}»")
        ok(res["rol"] == "El rol debe ser Administrador o Cajero.", "rol desconocido: mensaje")
        ok(res["bien"] is None, "datos válidos: sin mensaje")
        ok(res["antigua"] is None, "cuenta antigua con «@» conservando su nombre: sin mensaje")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba de CP-NFUN-01 (RF 1.1): la contraseña es alfanumérica (solo letras y números),
de al menos 8 caracteres, con al menos una letra y un número.

Aplica igual en alta, edición y recuperación (backend), y como ayuda visual en
usuarios.js / login.js (config.js). Las contraseñas ya guardadas no se invalidan.

Uso (desde backend/):  python3 pruebas/prueba_contrasenas.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_contrasenas.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from services.usuario_service import CODIGO_MAESTRO_RECUPERACION as CODIGO  # noqa: E402
from models import Usuario  # noqa: E402
from services.contrasenas import MENSAJE_POLITICA, cumple_politica, hashear  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


RECHAZADAS = ["Cafe123", "12345678", "abcdefgh", "Ar3c7%dY", "Cafe 2026", "Café2026", "Cafe2026 ", " Cafe2026", "Cafeñ2026", ""]
ACEPTADAS = ["Cafe2026", "admin123", "ABCDEFG1", "1234567a"]
MENSAJE = ("La contraseña debe tener al menos 8 caracteres y usar solo letras y números "
           "(sin símbolos ni espacios), con al menos una letra y un número.")

print("== Política (services/contrasenas.py)")
ok(MENSAJE_POLITICA == MENSAJE, "mensaje de negocio exacto")
for pwd in RECHAZADAS:
    ok(not cumple_politica(pwd), f"rechaza «{pwd}»")
for pwd in ACEPTADAS:
    ok(cumple_politica(pwd), f"acepta «{pwd}»")

seed.poblar_base()
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}

print("== Alta de usuario")
for i, pwd in enumerate(RECHAZADAS[:6]):
    r = c.post("/api/admin/usuarios", headers=A, json={"nombre_usuario": f"Prueba {i}", "correo": f"p{i}@x.mx", "contrasena": pwd, "rol": "Cajero"})
    if len(pwd) < 8:
        # Menos de 8: lo rechaza la validación del esquema (422), como antes; config.js lo traduce
        ok(r.status_code == 422, f"alta con «{pwd}» (corta) -> {r.status_code}")
    else:
        ok(r.status_code == 400 and r.json()["detail"] == MENSAJE, f"alta con «{pwd}» -> {r.status_code}")
r = c.post("/api/admin/usuarios", headers=A, json={"nombre_usuario": "Nueva Cajera", "correo": "nueva@x.mx", "contrasena": "Cafe2026", "rol": "Cajero"})
ok(r.status_code == 201, f"alta con «Cafe2026» -> {r.status_code}")
ID = r.json().get("id_usuario")
ok(c.post("/api/auth/login", json={"usuario": "nueva@x.mx", "contrasena": "Cafe2026"}).status_code == 200, "la nueva cuenta inicia sesión")

print("== Edición")
base = {"nombre_usuario": "Nueva Cajera", "correo": "nueva@x.mx", "rol": "Cajero", "estado": "Activo"}
for pwd in ("Ar3c7%dY", "Cafe 2026", "Café2026", "Cafe123"):
    r = c.put(f"/api/admin/usuarios/{ID}", headers=A, json={**base, "contrasena": pwd})
    ok(r.status_code == 400 and r.json()["detail"] == MENSAJE, f"editar con «{pwd}» -> {r.status_code}")
r = c.put(f"/api/admin/usuarios/{ID}", headers=A, json={**base, "contrasena": ""})
ok(r.status_code == 200, "editar sin contraseña conserva la actual")
r = c.put(f"/api/admin/usuarios/{ID}", headers=A, json={**base, "contrasena": "Nueva2027"})
ok(r.status_code == 200 and c.post("/api/auth/login", json={"usuario": "nueva@x.mx", "contrasena": "Nueva2027"}).status_code == 200,
   "editar con «Nueva2027» la cambia")

print("== Recuperación con código maestro")
for pwd in ("Ar3c7%dY", "Cafe 2026", "Café2026", "abcdefgh"):
    r = c.post("/api/auth/recuperar", json={"usuario": "nueva@x.mx", "codigo_maestro": CODIGO, "nueva_contrasena": pwd})
    ok(r.status_code == 400 and r.json()["detail"] == MENSAJE, f"recuperar con «{pwd}» -> {r.status_code}")
r = c.post("/api/auth/recuperar", json={"usuario": "nueva@x.mx", "codigo_maestro": CODIGO, "nueva_contrasena": "Cafe2026"})
ok(r.status_code == 200, "recuperar con «Cafe2026» -> 200")

print("== Las contraseñas ya guardadas no se invalidan")
with SessionLocal() as db:
    db.add(Usuario(nombre_usuario="Cuenta Antigua", correo="antigua@x.mx", contrasena=hashear("Ar3c7%dY"), rol="Cajero", estado="Activo"))
    db.commit()
ok(c.post("/api/auth/login", json={"usuario": "antigua@x.mx", "contrasena": "Ar3c7%dY"}).status_code == 200,
   "una cuenta con símbolos guardada antes sigue entrando")
ok(all(cumple_politica(p) for p in ("admin123", "cajero123")), "las contraseñas del seed cumplen la política")

# ---------------------------------------------------------------- frontend
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [casos, raiz] = process.argv.slice(-2);
const ctx = { console, window: { location: { protocol: "http:", hostname: "127.0.0.1", port: "8000", pathname: "/login.html" }, fetch: async () => ({}), addEventListener() {} },
              localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, document: { addEventListener() {} } };
ctx.window.window = ctx.window; ctx.location = ctx.window.location;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/config.js", "utf8"), ctx);
const res = {};
for (const p of JSON.parse(casos)) res[p] = vm.runInContext(`cumplePoliticaContrasena(${JSON.stringify(p)})`, ctx);
res.__mensaje = vm.runInContext("MENSAJE_POLITICA_CONTRASENA", ctx);
console.log(JSON.stringify(res));
"""
if not NODE:
    print("== Node no está instalado: se omiten las pruebas del frontend")
else:
    print("== Frontend (Node): config.js replica la política")
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(RECHAZADAS + ACEPTADAS), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(all(res[p] is False for p in RECHAZADAS) and all(res[p] is True for p in ACEPTADAS),
           "cumplePoliticaContrasena da el mismo resultado que el backend")
        ok(res["__mensaje"] == MENSAJE, "mismo mensaje que el backend")
    fuentes = {n: (RAIZ / "frontend" / "js" / n).read_text(encoding="utf-8") for n in ("usuarios.js", "login.js")}
    ok(all("cumplePoliticaContrasena" in t for t in fuentes.values()), "usuarios.js y login.js usan la política compartida")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

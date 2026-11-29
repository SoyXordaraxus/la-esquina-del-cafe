"""
CP-INT-05: en el login, una contraseña corta responde igual que una incorrecta
("Usuario o contraseña incorrectos.", 401) y nunca menciona la regla de 8 caracteres.
Solo se exige que usuario y contraseña no estén vacíos.

Uso (desde backend/):  python3 pruebas/prueba_login_contrasena_corta.py
"""
import os
import re
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_login_corta.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402
from services import intentos_login  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
c = TestClient(app)


def login(usuario, contrasena):
    return c.post("/api/auth/login", json={"usuario": usuario, "contrasena": contrasena})


print("== Contraseña corta = contraseña incorrecta")
mala = login("admin@esquinadelcafe.mx", "otraclave99")
for pwd in ("abc", "1234567", "a"):
    r = login("admin@esquinadelcafe.mx", pwd)
    ok(r.status_code == mala.status_code == 401 and r.json() == mala.json(),
       f"'{pwd}' -> {r.status_code} {r.json()} (igual que una incorrecta)")
    ok("8" not in r.json()["detail"] and "caracter" not in r.json()["detail"].lower(), "no menciona la regla de 8 caracteres")
r = login("nadie-existe", "abc")
ok(r.status_code == 401 and r.json() == mala.json(), "usuario inexistente con contraseña corta -> mismo mensaje")
intentos_login.reiniciar_todo()

print("== Campos vacíos")
for u, p in (("", "admin123"), ("admin@esquinadelcafe.mx", ""), ("   ", "   ")):
    r = login(u, p)
    ok(r.status_code == 400 and "8" not in r.json()["detail"], f"usuario={u!r} contraseña={p!r} -> {r.status_code}: {r.json()['detail']}")

print("== El login correcto sigue funcionando")
ok(login("admin@esquinadelcafe.mx", "admin123").status_code == 200, "admin con su contraseña -> 200")

print("== login.html no valida longitud en el navegador")
html = (RAIZ / "frontend" / "login.html").read_text(encoding="utf-8")
campo = re.search(r'<input[^>]*id="login-password"[^>]*>', html).group(0)
ok("minlength" not in campo and "pattern" not in campo, f"el campo de contraseña del login no tiene minlength: {campo}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

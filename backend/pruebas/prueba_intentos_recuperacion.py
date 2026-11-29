"""
Prueba del límite de intentos en "Olvidé mi contraseña" (POST /api/auth/recuperar): 5 fallos
por cuenta en 15 minutos -> 429 "Demasiados intentos, espera unos minutos." aunque después se
escriba el código correcto; bitácora RECUPERACION_BLOQUEADA. El conteo ("rec:") es aparte del
de inicio de sesión: no se mezclan.

Uso (desde backend/):  python3 pruebas/prueba_intentos_recuperacion.py
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_intentos_rec.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora, Usuario  # noqa: E402
from services import intentos_login  # noqa: E402
from services.usuario_service import CODIGO_MAESTRO_RECUPERACION as CODIGO  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


ahora = [5000.0]
intentos_login._reloj = lambda: ahora[0]

seed.poblar_base()
c = TestClient(app)
MENSAJE = "Demasiados intentos, espera unos minutos."


def recuperar(usuario, codigo, nueva="Nueva2026"):
    return c.post("/api/auth/recuperar", json={"usuario": usuario, "codigo_maestro": codigo, "nueva_contrasena": nueva})


def login(usuario, contrasena):
    return c.post("/api/auth/login", json={"usuario": usuario, "contrasena": contrasena})


def bitacora(accion):
    with SessionLocal() as db:
        return [(b.id_usuario, b.detalle) for b in db.query(Bitacora).filter(Bitacora.accion == accion).order_by(Bitacora.id_bitacora)]


with SessionLocal() as db:
    osv = db.query(Usuario).filter(Usuario.nombre_usuario == "Osvaldo Vazquez").one()
    ID_OSV, CORREO_OSV = osv.id_usuario, osv.correo

print("== 5 códigos incorrectos -> bloqueo")
for i in range(1, 5):
    r = recuperar("Osvaldo Vazquez", f"MALO-{i}")
    ok(r.status_code == 403, f"código incorrecto {i} -> {r.status_code}")
r = recuperar(CORREO_OSV, "MALO-5")   # el correo de la misma cuenta suma al mismo conteo
ok(r.status_code == 403, f"intento 5 (con el correo de la cuenta) -> {r.status_code}")
r = recuperar("Osvaldo Vazquez", CODIGO)
ok(r.status_code == 429 and r.json()["detail"] == MENSAJE, f"código correcto durante el bloqueo -> {r.status_code}: {r.json()['detail']}")
ok(login("Osvaldo Vazquez", "Nueva2026").status_code == 401, "la contraseña no cambió durante el bloqueo")
ok(recuperar("admin@esquinadelcafe.mx", "MALO").status_code == 403, "otras cuentas no se bloquean")

print("== Bitácora")
bloq = bitacora("RECUPERACION_BLOQUEADA")
ok(len(bloq) == 1 and bloq[0][0] == ID_OSV, f"un RECUPERACION_BLOQUEADA en la cuenta afectada ({len(bloq)})")
fallidas = [d for i, d in bitacora("RECUPERACION_FALLIDA") if i == ID_OSV]
ok(len(fallidas) == 5 and "intento 5 de 5" in fallidas[-1], f"5 RECUPERACION_FALLIDA con número de intento: {fallidas[-1:]}")
ok(not any("MALO" in d for _, d in bitacora("RECUPERACION_FALLIDA")), "la bitácora no guarda los códigos intentados")

print("== Conteo independiente del login")
r = login("Osvaldo Vazquez", "cajero123")
ok(r.status_code == 200, f"con la recuperación bloqueada, el login con la contraseña correcta funciona -> {r.status_code}")
for i in range(5):
    login("Andres Mosso", "mala12345")
ok(login("Andres Mosso", "admin123").status_code == 429, "control: el login de Andres Mosso queda bloqueado")
with SessionLocal() as db:
    admin = db.query(Usuario).filter(Usuario.nombre_usuario == "Andres Mosso").one()
ok(recuperar(admin.nombre_usuario, CODIGO, "Admin2027").status_code == 200,
   "con el login bloqueado, la recuperación con el código correcto funciona (y quita el bloqueo del login)")
ok(login("Andres Mosso", "Admin2027").status_code == 200, "entra con la contraseña recuperada")

print("== El bloqueo vence a los 15 minutos")
ahora[0] += 14 * 60
ok(recuperar("Osvaldo Vazquez", CODIGO).status_code == 429, "a los 14 min sigue bloqueado")
ahora[0] += 61
r = recuperar("Osvaldo Vazquez", CODIGO)
ok(r.status_code == 200, f"a los 15 min la recuperación funciona -> {r.status_code}")
ok(login("Osvaldo Vazquez", "Nueva2026").status_code == 200, "entra con la contraseña nueva")

print("== Una recuperación correcta reinicia el conteo")
for i in range(4):
    recuperar("Osvaldo Vazquez", "MALO")
ok(recuperar("Osvaldo Vazquez", CODIGO, "Otra2026").status_code == 200, "4 fallos y luego correcto -> se cambia")
ok(recuperar("Osvaldo Vazquez", "MALO").status_code == 403, "el siguiente fallo vuelve a contar desde 1 (no bloquea)")
intentos_login.reiniciar_todo()

print("== Usuario inexistente y otros fallos también cuentan")
for i in range(5):
    recuperar("nadie-existe", CODIGO)
r = recuperar("nadie-existe", CODIGO)
ok(r.status_code == 429, f"usuario inexistente: 5 intentos (404) y el sexto -> {r.status_code}")
inex = [d for _, d in bitacora("RECUPERACION_BLOQUEADA") if "inexistente 'nadie-existe'" in d]
ok(len(inex) == 1, "su bloqueo queda en bitácora identificado")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba del límite de intentos fallidos de inicio de sesión: 5 por cuenta en 15 minutos ->
bloqueo temporal (429, "Demasiados intentos, espera unos minutos.") aunque después se escriba
la contraseña correcta; cada intento fallido queda en bitácora.

Uso (desde backend/):  python3 pruebas/prueba_intentos_login.py
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_intentos.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora, Usuario  # noqa: E402
from services import intentos_login  # noqa: E402
from services.usuario_service import CODIGO_MAESTRO_RECUPERACION  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


# Reloj simulado
ahora = [1000.0]
intentos_login._reloj = lambda: ahora[0]

seed.poblar_base()
c = TestClient(app)
MENSAJE = "Demasiados intentos, espera unos minutos."


def login(usuario, contrasena):
    return c.post("/api/auth/login", json={"usuario": usuario, "contrasena": contrasena})


def bitacora(accion):
    with SessionLocal() as db:
        return [(b.id_usuario, b.detalle) for b in db.query(Bitacora).filter(Bitacora.accion == accion).order_by(Bitacora.id_bitacora)]


with SessionLocal() as db:
    osv = db.query(Usuario).filter(Usuario.nombre_usuario == "Osvaldo Vazquez").one()
    ID_OSV, CORREO_OSV = osv.id_usuario, osv.correo

print("== 5 intentos fallidos -> bloqueo")
for i in range(1, 5):
    r = login("Osvaldo Vazquez", f"mala{i}2345")
    ok(r.status_code == 401 and r.json()["detail"] == "Usuario o contraseña incorrectos.", f"intento fallido {i} -> {r.status_code}")
r = login(CORREO_OSV, "mala52345")   # el correo de la misma cuenta suma al mismo conteo
ok(r.status_code == 401, f"intento 5 (con el correo de la cuenta) -> {r.status_code}")
r = login("Osvaldo Vazquez", "cajero123")
ok(r.status_code == 429 and r.json()["detail"] == MENSAJE, f"contraseña correcta durante el bloqueo -> {r.status_code}: {r.json()['detail']}")
r = login(CORREO_OSV, "cajero123")
ok(r.status_code == 429, "también bloqueado al entrar con el correo")
r = login("admin@esquinadelcafe.mx", "admin123")
ok(r.status_code == 200, "otras cuentas no se bloquean")

print("== Bitácora")
fallidas = bitacora("SESION_FALLIDA")
ok(len(fallidas) == 5 and all(i == ID_OSV for i, _ in fallidas), f"5 SESION_FALLIDA en la cuenta afectada ({len(fallidas)})")
ok("intento 5 de 5" in fallidas[-1][1], f"el detalle lleva el número de intento: {fallidas[-1][1]}")
ok(not any("mala" in d for _, d in fallidas), "la bitácora no guarda las contraseñas intentadas")
bloq = bitacora("SESION_BLOQUEADA")
ok(len(bloq) == 1 and bloq[0][0] == ID_OSV, "un SESION_BLOQUEADA al llegar al límite")
ok(len(bitacora("SESION_FALLIDA")) == 5, "los intentos durante el bloqueo no inundan la bitácora")

print("== El bloqueo vence a los 15 minutos")
ahora[0] += 14 * 60
ok(login("Osvaldo Vazquez", "cajero123").status_code == 429, "a los 14 min sigue bloqueado")
ahora[0] += 61
r = login("Osvaldo Vazquez", "cajero123")
ok(r.status_code == 200, f"a los 15 min entra con la contraseña correcta -> {r.status_code}")

print("== El login correcto reinicia el conteo")
for i in range(4):
    login("Osvaldo Vazquez", "otramala1")
ok(login("Osvaldo Vazquez", "cajero123").status_code == 200, "4 fallos y luego correcto -> entra")
ok(login("Osvaldo Vazquez", "otramala1").status_code == 401, "el siguiente fallo vuelve a contar desde 1 (no bloquea)")
intentos_login.reiniciar_todo()

print("== Fallos espaciados no bloquean (ventana de 15 min)")
for i in range(6):
    r = login("Osvaldo Vazquez", "espaciada1")
    ahora[0] += 4 * 60
ok(r.status_code == 401, f"6 fallos con 4 min entre ellos -> nunca 429 ({r.status_code})")
intentos_login.reiniciar_todo()

print("== Usuario inexistente")
for i in range(5):
    login("nadie-existe", "cualquiera1")
r = login("nadie-existe", "cualquiera1")
ok(r.status_code == 429, f"también se limita un usuario inexistente -> {r.status_code}")
inex = [d for _, d in bitacora("SESION_FALLIDA") if "inexistente 'nadie-existe'" in d]
ok(len(inex) == 5, f"sus intentos quedan en bitácora identificados ({len(inex)})")

print("== Recuperar la contraseña quita el bloqueo")
for i in range(5):
    login("Osvaldo Vazquez", "mala12345")
ok(login("Osvaldo Vazquez", "cajero123").status_code == 429, "bloqueado")
r = c.post("/api/auth/recuperar", json={"usuario": "Osvaldo Vazquez", "codigo_maestro": CODIGO_MAESTRO_RECUPERACION,
                                        "nueva_contrasena": "Nueva2026"})
ok(r.status_code == 200, "recuperación con código maestro")
ok(login("Osvaldo Vazquez", "Nueva2026").status_code == 200, "entra con la contraseña nueva sin esperar")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

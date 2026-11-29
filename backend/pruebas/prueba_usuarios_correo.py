"""
Prueba de CP-FUN-01 (recomendación del tester): el correo del usuario es opcional.

  - Se pueden crear dos usuarios sin correo; una cadena vacía se guarda como NULL.
  - Si se captura, se valida el formato y que sea único (repetirlo falla).
  - El login y la recuperación siguen aceptando "usuario o correo".
  - Pantalla: etiqueta "Correo electrónico (opcional)" y sin `required`.

Uso (desde backend/):  python3 pruebas/prueba_usuarios_correo.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_correo.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from services.usuario_service import CODIGO_MAESTRO_RECUPERACION as CODIGO  # noqa: E402
from models import Usuario  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}


def alta(nombre, correo=..., pwd="Cafe2026"):
    cuerpo = {"nombre_usuario": nombre, "contrasena": pwd, "rol": "Cajero"}
    if correo is not ...:
        cuerpo["correo"] = correo
    return c.post("/api/admin/usuarios", headers=A, json=cuerpo)


def correo_guardado(nombre):
    with SessionLocal() as db:
        return db.scalar(select(Usuario.correo).where(Usuario.nombre_usuario == nombre))


print("== Alta sin correo")
r1 = alta("Cajera Uno")
ok(r1.status_code == 201, f"sin campo correo -> {r1.status_code}")
r2 = alta("Cajero Dos", "")
ok(r2.status_code == 201, f"con correo vacío -> {r2.status_code}")
r3 = alta("Cajero Tres", "   ")
ok(r3.status_code == 201, "con correo en blanco -> 201")
ok(correo_guardado("Cajera Uno") is None and correo_guardado("Cajero Dos") is None and correo_guardado("Cajero Tres") is None,
   "los tres quedan con correo NULL (no cadena vacía)")

print("== Correo capturado: formato y único")
r = alta("Cajero Cuatro", "cuatro@cafe.mx")
ok(r.status_code == 201 and correo_guardado("Cajero Cuatro") == "cuatro@cafe.mx", "con correo válido -> 201")
r = alta("Cajero Cinco", "CUATRO@cafe.mx")
ok(r.status_code == 409 and "ya está registrado" in r.json()["detail"], f"correo repetido -> 409: {r.json().get('detail')}")
r = alta("Cajero Seis", "sin-arroba")
ok(r.status_code == 400 and "correo" in r.json()["detail"].lower(), "correo con formato inválido -> 400")
r = alta("", "")
ok(r.status_code == 400 and r.json()["detail"] == "El nombre de usuario es obligatorio.", "el nombre sigue siendo obligatorio")

print("== Edición")
id_uno = r1.json()["id_usuario"]
base = {"nombre_usuario": "Cajera Uno", "rol": "Cajero", "estado": "Activo"}
r = c.put(f"/api/admin/usuarios/{id_uno}", headers=A, json={**base, "correo": "uno@cafe.mx"})
ok(r.status_code == 200 and correo_guardado("Cajera Uno") == "uno@cafe.mx", "agregar correo al editar")
r = c.put(f"/api/admin/usuarios/{id_uno}", headers=A, json={**base, "correo": "cuatro@cafe.mx"})
ok(r.status_code == 409, "editar con el correo de otro -> 409")
r = c.put(f"/api/admin/usuarios/{id_uno}", headers=A, json={**base, "correo": ""})
ok(r.status_code == 200 and correo_guardado("Cajera Uno") is None, "quitar el correo al editar -> NULL")

print("== Login y recuperación con usuario o correo")
ok(c.post("/api/auth/login", json={"usuario": "Cajero Dos", "contrasena": "Cafe2026"}).status_code == 200, "login por nombre de un usuario sin correo")
ok(c.post("/api/auth/login", json={"usuario": "cuatro@cafe.mx", "contrasena": "Cafe2026"}).status_code == 200, "login por correo")
ok(c.post("/api/auth/login", json={"usuario": "", "contrasena": "Cafe2026"}).status_code == 400, "login con usuario vacío no coincide con correos NULL")
r = c.post("/api/auth/recuperar", json={"usuario": "Cajero Dos", "codigo_maestro": CODIGO, "nueva_contrasena": "Nueva2026"})
ok(r.status_code == 200, "recuperación por nombre de un usuario sin correo")
r = c.post("/api/auth/recuperar", json={"usuario": "cuatro@cafe.mx", "codigo_maestro": CODIGO, "nueva_contrasena": "Nueva2026"})
ok(r.status_code == 200, "recuperación por correo")
lista = {u["nombre_usuario"]: u for u in c.get("/api/admin/usuarios", headers=A).json()["usuarios"]}
ok(lista["Cajero Dos"]["correo"] is None, "la lista de usuarios devuelve correo vacío como null")

print("== Pantalla de usuarios")
html = (RAIZ / "frontend" / "usuarios.html").read_text(encoding="utf-8")
js = (RAIZ / "frontend" / "js" / "usuarios.js").read_text(encoding="utf-8")
ok("Correo electrónico (opcional)" in html and 'id="usr-correo" required' not in html, "etiqueta «Correo electrónico (opcional)» y sin required")
ok("El correo electrónico es obligatorio" not in js, "usuarios.js ya no exige el correo")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba de la clave de sesión (SECRET_KEY): sin la variable de entorno se genera una clave
aleatoria, se guarda en un archivo local con permisos restringidos y se reutiliza; la clave
fija antigua ("esquina-del-cafe-clave-de-desarrollo") ya no sirve para fabricar tokens.

Uso (desde backend/):  python3 pruebas/prueba_clave_sesion.py
"""
import os
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
CARPETA = tempfile.mkdtemp(prefix="secretos_")
os.environ["ESQUINA_SECRETOS_DIR"] = CARPETA
os.environ.pop("SECRET_KEY", None)
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_clave.db"

from fastapi.testclient import TestClient  # noqa: E402
from jose import jwt  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402
from services import sesion  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


CLAVE_ANTIGUA = "esquina-del-cafe-clave-de-desarrollo"
archivo = Path(CARPETA) / ".clave_sesion"

print("== Clave generada al arrancar sin SECRET_KEY")
ok(archivo.exists(), "se creó el archivo .clave_sesion")
guardada = archivo.read_text(encoding="utf-8").strip()
ok(guardada == sesion.SECRET_KEY, "la clave en uso es la del archivo")
ok(sesion.SECRET_KEY != CLAVE_ANTIGUA, "no es la clave fija antigua")
ok(len(sesion.SECRET_KEY) >= 60, f"clave larga ({len(sesion.SECRET_KEY)} caracteres, token_urlsafe(48))")
if os.name == "posix":
    modo = stat.S_IMODE(archivo.stat().st_mode)
    ok(modo == 0o600, f"permisos 0600 (son {oct(modo)})")

print("== Se reutiliza en el siguiente arranque y respeta SECRET_KEY")
codigo = "import sys; sys.path.insert(0, '.'); from services.sesion import SECRET_KEY; print(SECRET_KEY)"
entorno = {k: v for k, v in os.environ.items() if k != "SECRET_KEY"}
r = subprocess.run([sys.executable, "-c", codigo], cwd=str(RAIZ / "backend"), env=entorno, capture_output=True, text=True)
ok(r.stdout.strip() == guardada, "otro proceso lee la misma clave del archivo")
r = subprocess.run([sys.executable, "-c", codigo], cwd=str(RAIZ / "backend"),
                   env=dict(entorno, SECRET_KEY="clave-de-entorno-de-prueba"), capture_output=True, text=True)
ok(r.stdout.strip() == "clave-de-entorno-de-prueba", "con SECRET_KEY definida se usa esa")
r = subprocess.run([sys.executable, "-c", codigo], cwd=str(RAIZ / "backend"),
                   env=dict(entorno, SECRET_KEY="cambia-esto-por-un-texto-largo-y-secreto"), capture_output=True, text=True)
ok(r.stdout.strip() == guardada, "el valor de ejemplo de .env.ejemplo se ignora (usa la clave local)")
otra = tempfile.mkdtemp(prefix="secretos_otra_")
r = subprocess.run([sys.executable, "-c", codigo], cwd=str(RAIZ / "backend"),
                   env=dict(entorno, ESQUINA_SECRETOS_DIR=otra), capture_output=True, text=True)
ok(r.stdout.strip() and r.stdout.strip() != guardada, "en otra instalación se genera otra clave distinta")

print("== Tokens")
seed.poblar_base()
c = TestClient(app)
admin = c.post("/api/auth/login", json={"usuario": "admin@esquinadelcafe.mx", "contrasena": "admin123"}).json()
r = c.get("/api/admin/usuarios", headers={"Authorization": f"Bearer {admin['token']}"})
ok(r.status_code == 200, f"token del login funciona -> {r.status_code}")

expira = datetime.now(timezone.utc) + timedelta(hours=1)
falso = jwt.encode({"sub": str(admin["id_usuario"]), "rol": "Administrador", "exp": expira}, CLAVE_ANTIGUA, algorithm="HS256")
r = c.get("/api/admin/usuarios", headers={"Authorization": f"Bearer {falso}"})
ok(r.status_code == 401, f"token de Administrador firmado con la clave antigua -> {r.status_code}")
r = c.get(f"/api/admin/usuarios?token={falso}")
ok(r.status_code == 401, f"el mismo token por ?token= -> {r.status_code}")

print("== Código fuente")
fuente = (RAIZ / "backend" / "services" / "sesion.py").read_text(encoding="utf-8")
ok(CLAVE_ANTIGUA not in fuente, "services/sesion.py ya no tiene clave fija")
from services import secretos  # noqa: E402
ok(CLAVE_ANTIGUA in secretos.VALORES_PUBLICOS, "la clave antigua está en la lista de valores públicos que se ignoran")
ignorados = (RAIZ / ".gitignore").read_text(encoding="utf-8")
ok("backend/.clave_sesion" in ignorados, ".gitignore excluye backend/.clave_sesion")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba del código maestro de recuperación: sin CODIGO_MAESTRO se genera uno aleatorio en el
primer arranque, se guarda en un archivo local (0600, ignorado por git), se muestra una sola
vez en la consola y el antiguo CAFE-MAESTRO-2026 ya no sirve. Cada recuperación, exitosa o
fallida, queda en la bitácora. README y .env.ejemplo ya no publican un código que funcione.

Uso (desde backend/):  python3 pruebas/prueba_codigo_maestro.py
"""
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
CARPETA = tempfile.mkdtemp(prefix="secretos_")
os.environ["ESQUINA_SECRETOS_DIR"] = CARPETA
os.environ.pop("CODIGO_MAESTRO", None)
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_codigo.db"

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


ANTIGUO = "CAFE-MAESTRO-2026"
BACKEND = str(RAIZ / "backend")
LEER = "import sys; sys.path.insert(0, '.'); from services.secretos import codigo_maestro; codigo_maestro()"
entorno = {k: v for k, v in os.environ.items() if k != "CODIGO_MAESTRO"}

print("== Primer arranque sin CODIGO_MAESTRO")
r1 = subprocess.run([sys.executable, "-c", LEER], cwd=BACKEND, env=entorno, capture_output=True, text=True)
archivo = Path(CARPETA) / ".codigo_maestro"
ok(archivo.exists(), "se creó el archivo .codigo_maestro")
codigo = archivo.read_text(encoding="utf-8").strip()
ok(re.fullmatch(r"[A-Z2-9]{4}(-[A-Z2-9]{4}){3}", codigo) is not None, f"código aleatorio con formato legible ({len(codigo)} caracteres)")
ok(codigo != ANTIGUO, "no es el código antiguo")
ok(codigo in r1.stdout and "solo esta vez" in r1.stdout, "se muestra en la consola con instrucciones")
if os.name == "posix":
    modo = stat.S_IMODE(archivo.stat().st_mode)
    ok(modo == 0o600, f"permisos 0600 (son {oct(modo)})")

print("== Siguientes arranques")
r2 = subprocess.run([sys.executable, "-c", LEER + "; print(codigo_maestro())"], cwd=BACKEND, env=entorno, capture_output=True, text=True)
ok(r2.stdout.strip() == codigo, "se reutiliza el mismo código")
ok("solo esta vez" not in r2.stdout, "ya no se vuelve a mostrar en la consola")
r3 = subprocess.run([sys.executable, "-c", LEER + "; print(codigo_maestro())"], cwd=BACKEND,
                    env=dict(entorno, CODIGO_MAESTRO="Mi-Codigo-Propio-2027"), capture_output=True, text=True)
ok(r3.stdout.strip() == "Mi-Codigo-Propio-2027", "con CODIGO_MAESTRO definido se usa ese")
for publico in (ANTIGUO, "EJEMPLO-NO-FUNCIONA"):
    r4 = subprocess.run([sys.executable, "-c", LEER + "; print(codigo_maestro())"], cwd=BACKEND,
                        env=dict(entorno, CODIGO_MAESTRO=publico), capture_output=True, text=True)
    ok(r4.stdout.strip() == codigo, f"CODIGO_MAESTRO={publico} (valor publicado) se ignora")

print("== Recuperación por la API y bitácora")
from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora  # noqa: E402
from services.usuario_service import CODIGO_MAESTRO_RECUPERACION  # noqa: E402

ok(CODIGO_MAESTRO_RECUPERACION == codigo, "el servicio usa el código del archivo")
seed.poblar_base()
c = TestClient(app)


def bitacora(accion):
    db = SessionLocal()
    try:
        return [b.detalle for b in db.query(Bitacora).filter(Bitacora.accion == accion).order_by(Bitacora.id_bitacora).all()]
    finally:
        db.close()


ADMIN = "admin@esquinadelcafe.mx"
r = c.post("/api/auth/recuperar", json={"usuario": ADMIN, "codigo_maestro": ANTIGUO, "nueva_contrasena": "Robada2026"})
ok(r.status_code == 403, f"CAFE-MAESTRO-2026 ya no cambia la contraseña del Administrador -> {r.status_code}")
r = c.post("/api/auth/login", json={"usuario": ADMIN, "contrasena": "Robada2026"})
ok(r.status_code == 401, "la contraseña del Administrador no cambió")
fallidas = bitacora("RECUPERACION_FALLIDA")
ok(len(fallidas) == 1 and "código maestro" in fallidas[0].lower(), f"intento con código incorrecto en bitácora: {fallidas[-1:]}")
ok(ANTIGUO not in " ".join(fallidas), "la bitácora no guarda el código intentado")

r = c.post("/api/auth/recuperar", json={"usuario": "nadie-existe", "codigo_maestro": codigo, "nueva_contrasena": "Nueva2026"})
ok(r.status_code == 404, f"usuario inexistente -> {r.status_code}")
r = c.post("/api/auth/recuperar", json={"usuario": "Osvaldo Vazquez", "codigo_maestro": codigo, "nueva_contrasena": "corta"})
ok(r.status_code == 400, f"contraseña que no cumple la política -> {r.status_code}")
fallidas = bitacora("RECUPERACION_FALLIDA")
ok(len(fallidas) == 3, f"cada intento fallido queda en bitácora ({len(fallidas)} registros)")
ok("inexistente 'nadie-existe'" in fallidas[1], "el intento con usuario inexistente se identifica en el detalle")
ok("corta" not in " ".join(fallidas), "la bitácora no guarda la contraseña intentada")

r = c.post("/api/auth/recuperar", json={"usuario": "Osvaldo Vazquez", "codigo_maestro": codigo, "nueva_contrasena": "Nueva2026"})
ok(r.status_code == 200, f"recuperación con el código correcto -> {r.status_code}")
exitosas = bitacora("RECUPERACION_CONTRASENA")
ok(len(exitosas) == 1 and "Osvaldo" in exitosas[0], "la recuperación exitosa queda en bitácora")
r = c.post("/api/auth/login", json={"usuario": "Osvaldo Vazquez", "contrasena": "Nueva2026"})
ok(r.status_code == 200, "se inicia sesión con la nueva contraseña")

print("== Documentación")
readme = (RAIZ / "README.md").read_text(encoding="utf-8")
ejemplo = (RAIZ / ".env.ejemplo").read_text(encoding="utf-8")
ok(ANTIGUO not in readme, "README ya no publica CAFE-MAESTRO-2026")
ok(ANTIGUO not in ejemplo, ".env.ejemplo ya no publica CAFE-MAESTRO-2026")
ok(not re.search(r"^CODIGO_MAESTRO=", ejemplo, re.M), ".env.ejemplo no define CODIGO_MAESTRO (solo ejemplo comentado)")
ok("backend/.codigo_maestro" in (RAIZ / ".gitignore").read_text(encoding="utf-8"), ".gitignore excluye backend/.codigo_maestro")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

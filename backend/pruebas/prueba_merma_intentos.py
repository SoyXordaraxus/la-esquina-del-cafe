"""
Prueba: RF 11.1 — límite de intentos de la contraseña de Administrador en Mermas.

Antes, desde Mermas se podían probar contraseñas de Administrador sin límite (el login sí
bloquea a los 5 intentos) y los intentos fallidos no quedaban en la bitácora.

  - Conteo propio por usuario que captura ("merma:id:<id_usuario>"), 5 fallos en 15 min,
    independiente del conteo del inicio de sesión.
  - Cada fallo -> bitácora AUTORIZACION_MERMA_FALLIDA (sin la contraseña) aunque la
    merma se anule; al 5.º -> 429 MENSAJE_BLOQUEO y AUTORIZACION_MERMA_BLOQUEADA.
  - Bloqueado: ni la contraseña correcta aplica la merma (429) hasta que pase la ventana.
  - Una autorización correcta limpia el conteo.
  - mermas.js muestra el 429 dentro del modal de contraseña.

Uso (desde backend/):  python3 pruebas/prueba_merma_intentos.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_merma_intentos.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora, LoteInsumo, Merma, Usuario  # noqa: E402
from services import intentos_login  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


AHORA = [1000.0]
intentos_login._reloj = lambda: AHORA[0]     # reloj simulado del límite de intentos


def saldo(id_lote):
    with SessionLocal() as db:
        return float(db.get(LoteInsumo, id_lote).cantidad_disponible)


def num_mermas():
    with SessionLocal() as db:
        return db.query(Merma).count()


def bitacora(accion, id_usuario=None):
    with SessionLocal() as db:
        q = db.query(Bitacora).filter(Bitacora.accion == accion)
        if id_usuario is not None:
            q = q.filter(Bitacora.id_usuario == id_usuario)
        return [b.detalle for b in q.order_by(Bitacora.id_bitacora)]


seed.poblar_base(con_ventas=False)
c = TestClient(app)
login_k = c.post("/api/auth/login", json={"usuario": "Osvaldo Vazquez", "contrasena": "cajero123"}).json()
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {login_k['token']}"}
ID_CAJERO = login_k["id_usuario"]
lotes = c.get("/api/almacen/lotes", headers=A).json()["lotes"]
LOTE = next(l for l in lotes if l["insumo"] == "Café molido" and l["cantidad_disponible"] >= 2000)   # $0.35/g
ID = LOTE["id_lote"]
GRANDE = {"id_lote": ID, "cantidad": 400, "motivo": "Derrame"}       # $140: pide contraseña
CHICA = {"id_lote": ID, "cantidad": 10, "motivo": "Derrame"}         # $3.50: no la pide
MALAS = ["no-es-esta", "Admin1234", "cajero123", "otra-mala", "quinta-mala"]


def merma(cuerpo, clave=None, headers=K):
    datos = dict(cuerpo)
    if clave is not None:
        datos["password_admin"] = clave
    return c.post("/api/almacen/mermas", headers=headers, json=datos)


print("== Intentos fallidos: 403 y bitácora aunque la merma se anule")
antes, n = saldo(ID), num_mermas()
for i, mala in enumerate(MALAS[:4], start=1):
    r = merma(GRANDE, mala)
    ok(r.status_code == 403 and "incorrecta" in r.json()["detail"], f"intento {i}: contraseña incorrecta -> {r.status_code}")
fallidos = bitacora("AUTORIZACION_MERMA_FALLIDA", ID_CAJERO)
ok(len(fallidos) == 4, f"4 intentos fallidos en la bitácora a nombre del Cajero ({len(fallidos)})")
ok("intento 4 de 5" in fallidos[-1] and "Café molido" in fallidos[-1] and "anulada" in fallidos[-1],
   f"el detalle dice qué merma y el número de intento: {fallidos[-1]!r}")
ok(not any(m in d for d in fallidos for m in MALAS), "la bitácora nunca guarda la contraseña escrita")
ok(saldo(ID) == antes and num_mermas() == n, "ningún intento fallido modificó el inventario")

print("== Al 5.º fallo: 429 y bloqueo")
r = merma(GRANDE, MALAS[4])
ok(r.status_code == 429 and r.json()["detail"] == intentos_login.MENSAJE_BLOQUEO, f"5.º intento -> {r.status_code} {r.json()['detail']!r}")
ok(len(bitacora("AUTORIZACION_MERMA_FALLIDA", ID_CAJERO)) == 5, "el 5.º intento también queda en la bitácora")
bloqueos = bitacora("AUTORIZACION_MERMA_BLOQUEADA", ID_CAJERO)
ok(len(bloqueos) == 1 and "15 min" in bloqueos[0], f"AUTORIZACION_MERMA_BLOQUEADA registrada: {bloqueos}")
r = merma(GRANDE, "admin123")
ok(r.status_code == 429, f"bloqueado: ni la contraseña correcta aplica la merma -> {r.status_code}")
ok(saldo(ID) == antes and num_mermas() == n, "bloqueado: el inventario no cambia")
r = merma(GRANDE)
ok(r.status_code == 403 and "AUTORIZACION_REQUERIDA" in r.json()["detail"],
   "sin contraseña sigue pidiendo autorización (abre el modal, que mostrará el bloqueo)")
r = merma(CHICA)
ok(r.status_code == 200, f"bloqueado: una merma de $100 o menos (no pide contraseña) se registra -> {r.status_code}")

print("== El conteo es por usuario y aparte del inicio de sesión")
r = merma(GRANDE, "admin123", headers=A)
ok(r.status_code == 200, f"el Administrador (otro usuario) sí puede autorizar su merma -> {r.status_code}")
r = c.post("/api/auth/login", json={"usuario": "Osvaldo Vazquez", "contrasena": "cajero123"})
ok(r.status_code == 200, f"el Cajero bloqueado en Mermas sí puede iniciar sesión -> {r.status_code}")
ok(intentos_login.esta_bloqueado(f"merma:id:{ID_CAJERO}"), "la clave del conteo es merma:id:<id_usuario>")

print("== Pasada la ventana de 15 minutos")
AHORA[0] += intentos_login.VENTANA_SEGUNDOS
antes = saldo(ID)
r = merma(GRANDE, "admin123")
ok(r.status_code == 200 and abs(saldo(ID) - (antes - 400)) < 1e-6, f"15 min después la contraseña correcta aplica la merma -> {r.status_code}")

print("== Una autorización correcta limpia el conteo")
for mala in MALAS[:3]:
    merma(GRANDE, mala)
ok(merma(GRANDE, "admin123").status_code == 200, "3 fallos y luego la correcta -> 200")
codigos = [merma(GRANDE, mala).status_code for mala in MALAS[:4]]
ok(codigos == [403, 403, 403, 403], f"después de la correcta, 4 fallos más no bloquean (el conteo empezó de cero): {codigos}")
ok("intento 1 de 5" in bitacora("AUTORIZACION_MERMA_FALLIDA", ID_CAJERO)[-4], "la bitácora vuelve a contar desde 1")
intentos_login.reiniciar_todo()

print("== Frontend: el 429 se muestra en el modal de contraseña")
js = (RAIZ / "frontend" / "js" / "mermas.js").read_text(encoding="utf-8")
bloque = js[js.index("resp.status === 429"):js.index("resp.status === 429") + 500]
ok("error-modal-admin" in bloque and "pass-admin-modal" in bloque, "mermas.js pone el aviso del 429 en el modal y limpia la contraseña")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

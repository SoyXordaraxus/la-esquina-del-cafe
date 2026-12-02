"""
Prueba: RF 11.1 (SRS v1.2) — autorización de mermas mayores sin importar el rol.

"Cuando el valor económico de una merma registrada manualmente supera $100.00 MXN, el sistema
solicita la contraseña de un Administrador antes de aplicarla, SIN IMPORTAR EL ROL del usuario
que la captura."
  CA1: $100.00 o menos no pide contraseña.
  CA2: con contraseña correcta aplica la merma.
  CA3: con contraseña incorrecta anula y no modifica el inventario.
Se revisa para Cajero y para Administrador; vale la contraseña de cualquier Administrador
activo (no la de uno desactivado). RI 4: el Cajero sigue sin ver el monto; el Admin sí.

Uso (desde backend/):  python3 pruebas/prueba_merma_autorizacion_admin.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_merma_autorizacion.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import LoteInsumo, Merma  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


def saldo(id_lote):
    with SessionLocal() as db:
        return float(db.get(LoteInsumo, id_lote).cantidad_disponible)


def num_mermas():
    with SessionLocal() as db:
        return db.query(Merma).count()


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
lotes = c.get("/api/almacen/lotes", headers=A).json()["lotes"]
LOTE = next(l for l in lotes if l["insumo"] == "Café molido" and l["cantidad_disponible"] >= 2000)   # $0.35/g
ID = LOTE["id_lote"]

# Segundo Administrador activo y uno desactivado
r = c.post("/api/admin/usuarios", headers=A, json={"nombre_usuario": "Admin Dos", "contrasena": "Segunda2026", "rol": "Administrador"})
ok(r.status_code in (200, 201), f"se crea un segundo Administrador -> {r.status_code}")
r = c.post("/api/admin/usuarios", headers=A, json={"nombre_usuario": "Admin Tres", "contrasena": "Tercera2026", "rol": "Administrador"})
id_tres = r.json().get("id_usuario")
r = c.put(f"/api/admin/usuarios/{id_tres}", headers=A, json={"nombre_usuario": "Admin Tres", "rol": "Administrador", "estado": "Inactivo"})
ok(r.status_code == 200, f"se desactiva un tercer Administrador -> {r.status_code} {r.text[:120]}")

for rol, H in (("Cajero", K), ("Administrador", A)):
    print(f"== {rol}")
    # Vista previa: requiere autorización por encima de $100, cualquier rol
    v = c.post("/api/almacen/mermas/previsualizar", headers=H, json={"id_lote": ID, "cantidad": 400}).json()   # $140
    ok(v["requiere_autorizacion"] is True, f"previsualizar $140 -> requiere autorización: {v}")
    v = c.post("/api/almacen/mermas/previsualizar", headers=H, json={"id_lote": ID, "cantidad": 100}).json()   # $35
    ok(v["requiere_autorizacion"] is False, f"previsualizar $35 -> no requiere: {v}")
    if rol == "Cajero":
        ok("costo" not in v, "RI 4: el Cajero no ve el monto en la vista previa")
    else:
        ok(v.get("costo") == 35.0, "RI 4: el Administrador sí ve el monto en la vista previa")

    # CA1: $100.00 exactos no piden contraseña (frontera)
    antes = saldo(ID)
    r = c.post("/api/almacen/mermas", headers=H, json={"id_lote": ID, "cantidad": 285.71, "motivo": "Derrame"})   # $100.00
    ok(r.status_code == 200, f"CA1: merma de $100.00 sin contraseña -> 200 ({r.status_code})")
    ok(abs(saldo(ID) - (antes - 285.71)) < 1e-6, "CA1: se descontó del lote")

    # Sin contraseña > $100 -> 403 AUTORIZACION_REQUERIDA, inventario intacto
    antes, n = saldo(ID), num_mermas()
    r = c.post("/api/almacen/mermas", headers=H, json={"id_lote": ID, "cantidad": 400, "motivo": "Derrame"})
    ok(r.status_code == 403 and "AUTORIZACION_REQUERIDA" in r.json()["detail"],
       f"$140 sin contraseña -> 403 AUTORIZACION_REQUERIDA ({r.status_code})")
    ok(saldo(ID) == antes and num_mermas() == n, "sin contraseña no cambia el inventario ni guarda merma")

    # CA3: contraseña incorrecta (o de un Administrador desactivado) -> anula
    for etiqueta, clave in (("incorrecta", "no-es-esta"), ("de Admin desactivado", "Tercera2026"),
                            ("del Cajero", "cajero123")):
        r = c.post("/api/almacen/mermas", headers=H, json={"id_lote": ID, "cantidad": 400, "motivo": "Derrame",
                                                         "password_admin": clave})
        ok(r.status_code == 403 and "incorrecta" in r.json()["detail"], f"CA3: contraseña {etiqueta} -> 403 ({r.status_code})")
        ok(saldo(ID) == antes and num_mermas() == n, f"CA3: contraseña {etiqueta} no modifica el inventario")

    # CA2: contraseña correcta (de cualquier Administrador activo) -> aplica
    for clave in ("admin123", "Segunda2026"):
        antes = saldo(ID)
        r = c.post("/api/almacen/mermas", headers=H, json={"id_lote": ID, "cantidad": 400, "motivo": "Derrame",
                                                         "password_admin": clave})
        ok(r.status_code == 200, f"CA2: contraseña de un Administrador activo -> 200 ({r.status_code})")
        ok(abs(saldo(ID) - (antes - 400)) < 1e-6, "CA2: la merma se aplicó al lote")
        if rol == "Cajero":
            ok("costo_perdida" not in r.json(), "RI 4: la respuesta al Cajero no trae el monto")
        else:
            ok(r.json().get("costo_perdida") == 140.0, "RI 4: la respuesta al Administrador trae el monto")
    with SessionLocal() as db:
        ultima = db.query(Merma).order_by(Merma.id_merma.desc()).first()
        ok(ultima.autorizado_por is not None, "la merma guarda quién la autorizó")

print("== Frontend")
FRONT = RAIZ / "frontend"
html = (FRONT / "mermas.html").read_text(encoding="utf-8")
js = (FRONT / "js" / "mermas.js").read_text(encoding="utf-8")
ok("registradas por Cajero" not in html and "registradas por Cajero" not in js, "ya no dice 'registradas por Cajero'")
ok("para el rol Cajero" not in html, "el modal no limita la autorización al Cajero")
ok("sin importar quién la registre" in html and "sin importar quién la registre" in js, "el aviso aplica a cualquier rol")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

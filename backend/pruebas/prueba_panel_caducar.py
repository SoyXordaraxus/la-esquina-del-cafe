"""
Prueba de la tarjeta «Próximos a caducar» del Panel principal.

Antes contaba también los lotes ya caducados (el Panel decía 5 y Caducidades decía 3 por
vencer + 2 caducados). Ahora cuenta solo los que vencen en 5 días o menos y no están
caducados, igual que Caducidades (por_vencer); los caducados se cuentan aparte
(lotes_caducados) y siguen en la tabla de alertas.

Uso (desde backend/):  python3 pruebas/prueba_panel_caducar.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_panel_caducar.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Insumo, LoteInsumo  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
HOY = hoy_local()

# Escenario conocido: sin alertas de caducidad previas
with SessionLocal() as db:
    for lote in db.scalars(select(LoteInsumo)):
        if lote.caducidad is not None:
            lote.caducidad = HOY + timedelta(days=60)
            lote.estado = "Vigente" if float(lote.cantidad_disponible) > 0 else lote.estado
    db.commit()
    ID_PAN = db.scalar(select(Insumo.id_insumo).where(Insumo.nombre == "Pan para panini"))


def recibir(codigo, dias):
    r = c.post("/api/almacen/recepcion", headers=A, json={
        "id_insumo": ID_PAN, "cantidad_ingresada": 1, "unidad_compra": "paq", "costo_unitario": 60,
        "caducidad": str(HOY + timedelta(days=dias)), "codigo_lote": codigo})
    assert r.status_code == 201, r.text
    return r.json()["id_lote"]


# 3 por vencer (hoy, 3 y 5 días), 1 fuera de alerta (6 días) y 2 caducados
recibir("PC-HOY", 0)
recibir("PC-TRES", 3)
recibir("PC-CINCO", 5)
recibir("PC-SEIS", 6)
vencido = recibir("PC-VENCIDO", 1)
marcado = recibir("PC-MARCADO", 4)
with SessionLocal() as db:
    db.get(LoteInsumo, vencido).caducidad = HOY - timedelta(days=2)     # ya venció
    db.get(LoteInsumo, marcado).estado = "Caducado"                     # marcado Caducado antes de su fecha
    db.commit()

panel = c.get("/api/dashboard/resumen", headers=A).json()
cad = c.get("/api/almacen/caducidades/resumen", headers=A).json()
m = panel["metricas"]
print(f"Panel: {m['lotes_proximos_caducar']} próximos · {m.get('lotes_caducados')} caducados | "
      f"Caducidades: {cad['por_vencer']} por vencer · {cad['caducados']} caducados")

print("== «Próximos a caducar» = por vencer de Caducidades (sin caducados)")
ok(cad["por_vencer"] == 3 and cad["caducados"] == 2, f"Caducidades: 3 por vencer + 2 caducados ({cad})")
ok(m["lotes_proximos_caducar"] == 3, f"Panel: «Próximos a caducar» = 3, no 5 ({m['lotes_proximos_caducar']})")
ok(m["lotes_proximos_caducar"] == cad["por_vencer"], "Panel y Caducidades dicen lo mismo")
ok(m["lotes_caducados"] == cad["caducados"] == 2, "los caducados se cuentan aparte")

print("== Los caducados siguen en la tabla de alertas")
por_lote = {a["lote"]: a for a in panel["alertas"] if a.get("id_lote")}
ok(por_lote.get("PC-VENCIDO", {}).get("nivel_alerta") == "caducado" and por_lote.get("PC-MARCADO", {}).get("nivel_alerta") == "caducado",
   "PC-VENCIDO y PC-MARCADO aparecen como Caducado con «Registrar merma»")
ok(all(por_lote.get(k, {}).get("nivel_alerta") in ("urgente", "preventivo") for k in ("PC-HOY", "PC-TRES", "PC-CINCO")),
   "los 3 por vencer aparecen como urgente/preventivo")
ok("PC-SEIS" not in por_lote, "el que vence en 6 días no es alerta")

print("== Pantalla")
js = (RAIZ / "frontend" / "js" / "inicio.js").read_text(encoding="utf-8")
ok("kpi-caducar" in js and "lotes_proximos_caducar" in js, "inicio.js muestra lotes_proximos_caducar en la tarjeta")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

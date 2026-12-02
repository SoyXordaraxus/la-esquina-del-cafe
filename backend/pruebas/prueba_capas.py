"""
Prueba de CP-IMP-02 (Diseño v2.1, Fig. 1): separación por capas.
Las reglas de negocio viven en los servicios del backend, los controladores (routes/)
solo validan, aplican el rol y llaman al servicio, y el frontend solo pinta.

  - POST /api/almacen/mermas/previsualizar: al Cajero NO le llega el costo (RF 11.2), solo
    si requiere autorización; al Administrador sí. El límite de $100 solo está en el backend.
  - /api/almacen/lotes y /api/almacen/mermas no envían costos al Cajero.
  - nivel_alerta (caducado / urgente <= 3 días / preventivo 4-5 / ninguno) viene del backend.
  - mermas.js y caducidades.js ya no calculan costos, límites ni días de alerta.
  - Las rutas viven en módulos propios y el controlador solo llama al servicio.

Uso (desde backend/):  python3 pruebas/prueba_capas_inventario.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import re
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_capas_inventario.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Insumo, LoteInsumo  # noqa: E402
from services.inventario_service import LIMITE_MERMA_SIN_AUTORIZACION  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
lotes_admin = {l["codigo_lote"]: l for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"]}
cafe = lotes_admin["L-1009"]   # Café molido: $350/kg -> $0.35 por g


def tiene_dinero(obj):
    """¿La respuesta contiene algún campo de costo o un monto en pesos?"""
    texto = json.dumps(obj, ensure_ascii=False).lower()
    return any(k in texto for k in ("costo", "precio", "monto")) or re.search(r"\$\s?\d", texto) is not None


print("== Previsualizar merma (RF 11.1 / RF 11.2)")
r = c.post("/api/almacen/mermas/previsualizar", headers=K, json={"id_lote": cafe["id_lote"], "cantidad": 600})   # $210
ok(r.status_code == 200 and r.json()["requiere_autorizacion"] is True, f"Cajero, merma de $210: requiere autorización -> {r.json()}")
ok("costo" not in r.json() and not tiene_dinero({k: v for k, v in r.json().items() if k != "limite"}),
   f"la respuesta al Cajero NO contiene el costo: {r.json()}")
r = c.post("/api/almacen/mermas/previsualizar", headers=K, json={"id_lote": cafe["id_lote"], "cantidad": 100})   # $35
ok(r.status_code == 200 and r.json()["requiere_autorizacion"] is False and "costo" not in r.json(),
   f"Cajero, merma de $35: no requiere autorización y tampoco trae costo -> {r.json()}")
r = c.post("/api/almacen/mermas/previsualizar", headers=A, json={"id_lote": cafe["id_lote"], "cantidad": 600})
# SRS v1.2, RF 11.1: la contraseña se pide sin importar el rol (antes el Admin quedaba exento)
ok(r.status_code == 200 and r.json()["costo"] == 210.0 and r.json()["requiere_autorizacion"] is True,
   f"Administrador: ve el costo ($210.00) y también requiere autorización -> {r.json()}")
ok(r.json()["limite"] == LIMITE_MERMA_SIN_AUTORIZACION == 100.0, "el límite ($100) lo define el backend")
r = c.post("/api/almacen/mermas/previsualizar", headers=K, json={"id_lote": cafe["id_lote"], "cantidad": 999999})
ok(r.status_code == 400 and "saldo" in r.json()["detail"], f"cantidad mayor al saldo -> 400: {r.json().get('detail')}")
r = c.post("/api/almacen/mermas/previsualizar", headers=K, json={"id_lote": 999999, "cantidad": 1})
ok(r.status_code == 404, "lote inexistente -> 404")

print("== El Cajero no recibe costos en lotes ni mermas")
lotes_cajero = c.get("/api/almacen/lotes", headers=K).json()["lotes"]
ok(lotes_cajero and not any("costo_unitario" in l or "costo_unitario_base" in l for l in lotes_cajero), "/lotes sin costos para el Cajero")
ok("costo_unitario_base" in cafe, "/lotes con costos para el Administrador")
r = c.post("/api/almacen/mermas", headers=K, json={"id_lote": cafe["id_lote"], "cantidad": 10, "motivo": "Derrame"})
ok(r.status_code == 200, "el Cajero registra una merma pequeña sin autorización")
mermas_cajero = c.get("/api/almacen/mermas", headers=K).json()["mermas"]
ok(mermas_cajero and not any("costo_perdida" in m for m in mermas_cajero), "/mermas sin costo para el Cajero")
ok("costo_perdida" in c.get("/api/almacen/mermas", headers=A).json()["mermas"][0], "/mermas con costo para el Administrador")
r = c.post("/api/almacen/mermas", headers=K, json={"id_lote": cafe["id_lote"], "cantidad": 600, "motivo": "Derrame"})
ok(r.status_code == 403 and r.json()["detail"].startswith("AUTORIZACION_REQUERIDA"), "registrar > $100 sin clave sigue pidiendo autorización (403)")

print("== nivel_alerta desde el backend (RF 6.1)")
hoy = hoy_local()
with SessionLocal() as db:
    id_pan = db.scalar(select(Insumo.id_insumo).where(Insumo.nombre == "Pan para panini"))
    for dias, codigo in ((0, "NA-HOY"), (3, "NA-3"), (4, "NA-4"), (5, "NA-5"), (6, "NA-6")):
        db.add(LoteInsumo(id_insumo=id_pan, codigo_lote=codigo, cantidad_recibida=5, cantidad_disponible=5, costo_unitario=60,
                          caducidad=hoy + timedelta(days=dias), numero_factura=f"FAC-8{dias:03d}", estado="Vigente"))
    db.add(LoteInsumo(id_insumo=id_pan, codigo_lote="NA-VENCIDO", cantidad_recibida=5, cantidad_disponible=5, costo_unitario=60,
                      caducidad=hoy - timedelta(days=1), numero_factura="FAC-8999", estado="Vigente"))
    db.add(LoteInsumo(id_insumo=id_pan, codigo_lote="NA-AGOTADO", cantidad_recibida=5, cantidad_disponible=0, costo_unitario=60,
                      caducidad=hoy + timedelta(days=1), numero_factura="FAC-8998", estado="Agotado"))
    db.commit()
niveles = {l["codigo_lote"]: l["nivel_alerta"] for l in c.get("/api/almacen/lotes", headers=K).json()["lotes"] if l["codigo_lote"].startswith("NA-")}
ok(niveles == {"NA-HOY": "urgente", "NA-3": "urgente", "NA-4": "preventivo", "NA-5": "preventivo", "NA-6": "ninguno",
               "NA-VENCIDO": "caducado", "NA-AGOTADO": "ninguno"}, f"niveles: {niveles}")
todos = c.get("/api/almacen/lotes", headers=K).json()["lotes"]
res = c.get("/api/almacen/caducidades/resumen", headers=K).json()
ok(res["alertas"] == sum(1 for l in todos if l["nivel_alerta"] != "ninguno")
   and res["caducados"] == sum(1 for l in todos if l["nivel_alerta"] == "caducado"), f"el badge usa el mismo nivel_alerta: {res}")

alertas_panel = c.get("/api/dashboard/resumen", headers=A).json()["alertas"]
por_lote = {l["id_lote"]: l["nivel_alerta"] for l in todos}
ok(all("nivel_alerta" in a for a in alertas_panel)
   and all(a["nivel_alerta"] == por_lote[a["id_lote"]] for a in alertas_panel if a["accion"] != "Reabastecer"),
   "el Panel usa el mismo nivel_alerta que Caducidades")

print("== Frontend sin reglas de negocio")
mermas_js = (RAIZ / "frontend" / "js" / "mermas.js").read_text(encoding="utf-8")
cad_js = (RAIZ / "frontend" / "js" / "caducidades.js").read_text(encoding="utf-8")
ok("costo_unitario" not in mermas_js and not re.search(r">\s*100\b", mermas_js) and "/mermas/previsualizar" in mermas_js,
   "mermas.js no calcula el costo ni compara contra $100: usa /mermas/previsualizar")
ok("dias_restantes" not in cad_js and "nivel_alerta" in cad_js, "caducidades.js pinta nivel_alerta (no calcula días)")
caja_js = (RAIZ / "frontend" / "js" / "caja.js").read_text(encoding="utf-8")
ok(not any(f in caja_js for f in ("stockInsumos", "consumoComanda", "cuantosMasCaben", "stock_insumos", ".receta"))
   and "/validar-comanda" in caja_js, "caja.js ya no calcula el stock: usa POST /api/ventas/validar-comanda")

print("== Capas: rutas por módulo y controladores delgados")
rutas = RAIZ / "backend" / "routes"
ok(not (rutas / "almacen.py").exists() and all((rutas / f).exists() for f in ("recepcion.py", "caducidades.py", "mermas.py")),
   "almacen.py se dividió en recepcion.py, caducidades.py y mermas.py")
ok(not (rutas / "auth_tableros.py").exists() and all((rutas / f).exists() for f in ("auth.py", "panel.py", "inventario.py")),
   "auth_tableros.py se dividió en auth.py, panel.py e inventario.py")
for archivo in sorted(f.name for f in rutas.glob("*.py") if f.name != "__init__.py"):
    t = (rutas / archivo).read_text(encoding="utf-8")
    ok(not any(x in t for x in ("db.query(", "db.add(", "db.execute(", "db.scalars(", "commit()", "from models import Insumo", "LoteInsumo"))
       and ("_service" in t or "services." in t or "from services" in t),
       f"routes/{archivo}: sin consultas ni escrituras directas a la BD (llama al servicio)")
ok(not (rutas / "reportes_admin.py").exists() and all((rutas / f).exists() for f in ("reportes.py", "usuarios.py", "bitacora.py", "respaldos.py")),
   "reportes_admin.py se dividió en reportes.py, usuarios.py, bitacora.py y respaldos.py")
servicios = RAIZ / "backend" / "services"
ok(not [f.name for f in servicios.glob("*.py") if f.name != "sesion.py" and "from fastapi" in f.read_text(encoding="utf-8")],
   "los servicios no dependen de FastAPI (salvo sesion.py, que es la dependencia de autenticación)")
openapi = c.get("/openapi.json").json()["paths"]
esperadas = ["/api/almacen/catalogos", "/api/almacen/recepcion", "/api/almacen/lotes", "/api/almacen/caducidades/resumen",
             "/api/almacen/mermas", "/api/almacen/mermas/previsualizar"]
ok(all(r in openapi for r in esperadas), "se conservan las mismas URLs /api/almacen/... (más /mermas/previsualizar)")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

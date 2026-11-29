"""
Prueba de la convención ÚNICA del costo de lote (bug exploratorio 1).

  - Recepción captura el costo por UNIDAD DE COMPRA del catálogo (lo que dice la factura:
    $22 por L) y se guarda tal cual en lote_insumo.costo_unitario, con 4 decimales.
  - Costo por unidad base = costo_unitario / factor_conversion ($22/L -> $0.022 por ml), igual
    en mermas, PEPS (costo_aplicado de las ventas) y reportes: una sola función
    (inventario_service.costo_base_decimal).
  - Leche a $22/L, merma de 5 L = $110 -> al Cajero se le pide autorización; 4 L = $88 no.
  - costo_unitario es DECIMAL(12,4) (modelo, estructura.sql y migración MySQL).
  - recepcion.html/.js: la etiqueta dice "Costo por <unidad de compra>", no "unidad base".

Uso (desde backend/):  python3 pruebas/prueba_costo_lote.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import inspect as _inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_costo_lote.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import migraciones  # noqa: E402
import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import DetalleConsumoPeps, DetalleVenta, Insumo, LoteInsumo, Merma  # noqa: E402
from services import inventario_service, reportes_service, venta_service  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}

with SessionLocal() as db:
    LECHE = db.scalar(select(Insumo).where(Insumo.nombre == "Leche entera"))
    ID_LECHE = LECHE.id_insumo
    ok(LECHE.unidad_medida == "ml" and LECHE.unidad_compra == "L" and float(LECHE.factor_conversion) == 1000,
       "catálogo: Leche entera en ml, se compra por L (1 L = 1000 ml)")
CAD = str(hoy_local() + timedelta(days=20))

print("== Recepción: costo por unidad de compra ($22 por L), guardado tal cual")
r = c.post("/api/almacen/recepcion", headers=A, json={
    "id_insumo": ID_LECHE, "codigo_lote": "LECHE-22", "cantidad_ingresada": 10, "unidad_compra": "L",
    "costo_unitario": 22, "caducidad": CAD, "numero_factura": "FAC-2201"})
ok(r.status_code == 201 and r.json()["cantidad_guardada"] == 10000, f"10 L -> 10000 ml: {r.status_code} {r.json()}")
ID_LOTE = r.json().get("id_lote")
lote_api = next(l for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"] if l["id_lote"] == ID_LOTE)
ok(lote_api["costo_unitario"] == 22.0 and abs(lote_api["costo_unitario_base"] - 0.022) < 1e-9,
   f"costo_unitario $22 (por L) y costo por ml $0.022: {lote_api['costo_unitario']} / {lote_api['costo_unitario_base']}")

print("== Merma de 5 L = $110 -> el Cajero necesita autorización")
r = c.post("/api/almacen/mermas/previsualizar", headers=K, json={"id_lote": ID_LOTE, "cantidad": 5000})
ok(r.status_code == 200 and r.json()["requiere_autorizacion"] is True and "costo" not in r.json(),
   f"previsualizar (Cajero): requiere autorización y sin monto: {r.json()}")
r = c.post("/api/almacen/mermas/previsualizar", headers=A, json={"id_lote": ID_LOTE, "cantidad": 5000})
ok(r.json().get("costo") == 110.0, f"previsualizar (Administrador): costo $110.00 -> {r.json().get('costo')}")
r = c.post("/api/almacen/mermas/previsualizar", headers=K, json={"id_lote": ID_LOTE, "cantidad": 4000})
ok(r.json()["requiere_autorizacion"] is False, "4 L = $88 no requiere autorización")
r = c.post("/api/almacen/mermas", headers=K, json={"id_lote": ID_LOTE, "cantidad": 5000, "motivo": "Derrame"})
ok(r.status_code == 403 and "AUTORIZACION_REQUERIDA" in r.json()["detail"], f"sin contraseña -> 403: {r.json().get('detail')}")
r = c.post("/api/almacen/mermas", headers=K, json={"id_lote": ID_LOTE, "cantidad": 5000, "motivo": "Derrame",
                                                 "password_admin": "admin123"})
ok(r.status_code == 200, f"con contraseña de Administrador -> 200: {r.status_code}")
with SessionLocal() as db:
    merma = db.scalar(select(Merma).where(Merma.id_lote == ID_LOTE))
    ok(merma is not None and float(merma.costo_perdida) == 110.00 and merma.autorizado_por is not None,
       f"merma guardada: ${merma and float(merma.costo_perdida)} autorizada por #{merma and merma.autorizado_por}")
hoy = str(hoy_local())
rep = c.get("/api/admin/reportes", headers=A, params={"tipo": "mermas", "fecha_inicio": hoy, "fecha_fin": hoy}).json()
ok(any(f[-1] == "LECHE-22" and "110.00" in f[-2] for f in rep["filas"]), "reporte de mermas: $110.00 en el lote LECHE-22")

print("== PEPS y reporte de consumo usan la misma convención")
prods = {p["nombre"]: p for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]}
r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Efectivo", "monto_recibido": 50,
                                                 "detalles": [{"id_producto": prods["Latte"]["id_producto"], "cantidad": 1}]})
ok(r.status_code in (200, 201), f"venta de un Latte -> {r.status_code}")
with SessionLocal() as db:
    consumos = db.execute(
        select(DetalleConsumoPeps, LoteInsumo).join(LoteInsumo, LoteInsumo.id_lote == DetalleConsumoPeps.id_lote)
        .join(DetalleVenta, DetalleVenta.id_detalle == DetalleConsumoPeps.id_detalle_venta)
        .where(DetalleVenta.id_venta == r.json()["id_venta"], LoteInsumo.id_insumo == ID_LECHE)).all()
    esperado = sum(Decimal(str(float(p.cantidad_descontada))) * Decimal(str(float(l.costo_unitario))) / 1000 for p, l in consumos)
    aplicado = sum(Decimal(str(float(p.costo_aplicado))) for p, _ in consumos)
    ok(consumos and abs(aplicado - esperado) < Decimal("0.01"),
       f"costo_aplicado de la leche = ml × costo por L / 1000: {aplicado} vs {esperado:.2f}")
ok(venta_service._costo_base.__doc__ and "costo_base_decimal" in _inspect.getsource(venta_service._costo_base)
   and "costo_por_unidad_base" in _inspect.getsource(reportes_service._costo_base_lote),
   "ventas y reportes usan la función única de inventario_service")
ok(inventario_service.costo_base_decimal(None, None) == 0, "lote inexistente -> costo 0")

print("== Precisión DECIMAL(12,4)")
with SessionLocal() as db:
    col = LoteInsumo.__table__.c.costo_unitario.type
    ok((col.precision, col.scale) == (12, 4), f"modelo: DECIMAL({col.precision},{col.scale})")
r = c.post("/api/almacen/recepcion", headers=A, json={
    "id_insumo": ID_LECHE, "codigo_lote": "LECHE-FRAC", "cantidad_ingresada": 1, "unidad_compra": "L",
    "costo_unitario": 21.3456, "caducidad": CAD, "numero_factura": "FAC-2202"})
lote_api = next(l for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"] if l["id_lote"] == r.json()["id_lote"])
ok(lote_api["costo_unitario"] == 21.3456, f"conserva 4 decimales: {lote_api['costo_unitario']}")
estructura = (RAIZ / "backend" / "database" / "estructura.sql").read_text(encoding="utf-8")
ok("costo_unitario DECIMAL(12,4)" in estructura, "estructura.sql: costo_unitario DECIMAL(12,4)")
fuente = _inspect.getsource(migraciones._paso_costo_unitario_precision)
ok(migraciones._paso_costo_unitario_precision in migraciones.PASOS and "MODIFY costo_unitario DECIMAL(12,4)" in fuente,
   "migraciones.py amplía la columna en MySQL")

print("== Seed: costos por unidad de compra")
with SessionLocal() as db:
    costos = {i.nombre: float(l.costo_unitario) for l, i in db.execute(
        select(LoteInsumo, Insumo).join(Insumo, Insumo.id_insumo == LoteInsumo.id_insumo)
        .where(LoteInsumo.numero_factura.like("FAC-10%")))}
ok(costos.get("Café molido") == 350 and costos.get("Huevo") == 90 and costos.get("Pan para panini") == 60,
   f"$350 por kg de café, $90 por cja de 30 huevos, $60 por paq de 10 panes: {costos.get('Café molido')}, {costos.get('Huevo')}, {costos.get('Pan para panini')}")

print("== Frontend: etiqueta por unidad de compra")
html = (RAIZ / "frontend" / "recepcion.html").read_text(encoding="utf-8")
ok("(unidad base)" not in html and 'id="rec-costo-unidad"' in html and "Costo por" in html,
   "recepcion.html: «Costo por <unidad de compra> (MXN)», sin «unidad base»")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 1];
const elementos = {};
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", value: "", textContent: "", placeholder: "", style: {},
  addEventListener() {}, reset() {}, focus() {} };
const ctx = { console, URLSearchParams, setTimeout() {}, document: { addEventListener() {}, getElementById: el },
  window: { location: { search: "" } }, API_BASE: "", escaparHtml: t => String(t) };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/recepcion.js", "utf8"), ctx);
const res = {};
vm.runInContext(`actualizarEtiquetaCosto({ unidad_medida: "ml", unidad_compra: "L", factor_conversion: 1000 })`, ctx);
res.leche = [el("rec-costo-unidad").textContent, el("rec-costo").placeholder];
vm.runInContext(`actualizarEtiquetaCosto({ unidad_medida: "pza", unidad_compra: "cja", factor_conversion: 30 })`, ctx);
res.huevo = [el("rec-costo-unidad").textContent, el("rec-costo").placeholder];
console.log(JSON.stringify(res));
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de recepcion.js)")
else:
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["leche"][0] == "L" and "1 L = 1000 ml" in res["leche"][1], f"leche: «Costo por L», {res['leche'][1]}")
        ok(res["huevo"][0] == "cja" and "1 cja = 30 pza" in res["huevo"][1], f"huevo: «Costo por cja», {res['huevo'][1]}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

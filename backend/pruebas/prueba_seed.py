"""
Prueba de los datos iniciales (Fase 0, puntos 0.2 y 0.3).

  - Un solo insumo por concepto y sin unidades sueltas en el nombre (la unidad base
    ya la describe); los gramajes de presentación van entre paréntesis.
  - Panqué de mantequilla ($35.00) con su receta y sus insumos con lotes vigentes.
  - Las recetas solo usan insumos existentes y activos.
  - Las ventas del seed son ventas reales (detalle + consumo PEPS + movimientos).
  - seed.py es la única fuente de datos de prueba (no hay datos_prueba.sql).

Uso (desde backend/):  python3 pruebas/prueba_seed.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import re
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_seed.db"

from sqlalchemy import func, select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from models import (  # noqa: E402
    DetalleConsumoPeps, DetalleVenta, Insumo, LoteInsumo, MovimientoInventario, Producto, Receta, Venta,
)
from services.estados import ESTADOS_LOTE, LOTE_VIGENTE  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
db = SessionLocal()
insumos = {i.nombre: i for i in db.scalars(select(Insumo))}

print("== Catálogo de insumos sin duplicados ni unidades en el nombre")
ok(len(insumos) == db.scalar(select(func.count(Insumo.id_insumo))), "no hay nombres de insumo repetidos")
for viejo in ("Leche entera 1 L", "Café en grano 1 kg", "Yogur natural 150 g", "Azúcar a granel"):
    ok(viejo not in insumos, f"ya no existe «{viejo}»")
# Fuera de paréntesis no debe haber un número seguido de unidad (1 L, 150 g, 1 kg)
unidad_suelta = re.compile(r"\d+(?:[.,]\d+)?\s*(?:g|kg|ml|l|L|pza)\b")
con_unidad = [n for n in insumos if unidad_suelta.search(re.sub(r"\([^)]*\)", "", n))]
ok(not con_unidad, f"ningún nombre trae la unidad fuera de paréntesis: {con_unidad}")
ok("Yogur natural (envase de 150 g)" in insumos, "presentación entre paréntesis: «Yogur natural (envase de 150 g)»")
conceptos = {}
for n in insumos:
    base = re.sub(r"\s*\([^)]*\)", "", n).strip().lower()
    conceptos.setdefault(base, []).append(n)
ok(all(len(v) == 1 for v in conceptos.values()), f"un insumo por concepto: {[v for v in conceptos.values() if len(v) > 1]}")

print("== Panqué de mantequilla (casos del equipo evaluador)")
panque = db.scalar(select(Producto).where(Producto.nombre == "Panqué de mantequilla"))
ok(panque is not None and float(panque.precio_venta) == 35.00, "existe «Panqué de mantequilla» a $35.00")
receta = {db.get(Insumo, r.id_insumo).nombre: float(r.cantidad_necesaria)
          for r in db.scalars(select(Receta).where(Receta.id_producto == panque.id_producto))} if panque else {}
ok(receta == {"Harina de trigo": 50.0, "Mantequilla": 20.0, "Azúcar": 25.0, "Huevo": 0.5},
   f"receta: Harina 50 g, Mantequilla 20 g, Azúcar 25 g, Huevo 0.5 pza -> {receta}")
unidades = {n: insumos[n].unidad_medida for n in receta}
ok(unidades == {"Harina de trigo": "g", "Mantequilla": "g", "Azúcar": "g", "Huevo": "pza"}, f"unidades base: {unidades}")
hoy = hoy_local()
for n in receta:
    vigentes = db.scalars(select(LoteInsumo).where(
        LoteInsumo.id_insumo == insumos[n].id_insumo, LoteInsumo.estado == LOTE_VIGENTE,
        LoteInsumo.cantidad_disponible > 0, LoteInsumo.caducidad >= hoy)).all()
    ok(bool(vigentes), f"«{n}» tiene lotes vigentes")
huevo = sum(float(l.cantidad_disponible) for l in db.scalars(select(LoteInsumo).where(LoteInsumo.id_insumo == insumos["Huevo"].id_insumo)))
ok(huevo == 30, f"después de las ventas del seed quedan 30 huevos (3 panqués más -> 28.5): {huevo}")

print("== Recetas coherentes")
for r in db.scalars(select(Receta)):
    ins = db.get(Insumo, r.id_insumo)
    if ins is None or (ins.estado or "Activo") != "Activo" or float(r.cantidad_necesaria) <= 0:
        ok(False, f"receta #{r.id_receta} usa un insumo inexistente/inactivo o cantidad inválida")
ok(True, f"{db.scalar(select(func.count(Receta.id_receta)))} renglones de receta con insumos activos")
estados = {e for (e,) in db.execute(select(LoteInsumo.estado).distinct())}
ok(estados <= set(ESTADOS_LOTE), f"estados de lote solo Vigente/Agotado/Caducado: {sorted(estados)}")

print("== Ventas del seed: reales, con detalle y consumo PEPS")
ventas = db.scalars(select(Venta)).all()
ok(2 <= len(ventas) <= 3, f"{len(ventas)} ventas iniciales")
for v in ventas:
    detalles = db.scalars(select(DetalleVenta).where(DetalleVenta.id_venta == v.id_venta)).all()
    suma = round(sum(float(d.subtotal) for d in detalles), 2)
    peps = db.scalar(select(func.count(DetalleConsumoPeps.id_consumo)).join(
        DetalleVenta, DetalleVenta.id_detalle == DetalleConsumoPeps.id_detalle_venta).where(DetalleVenta.id_venta == v.id_venta))
    movs = db.scalar(select(func.count(MovimientoInventario.id_movimiento)).where(MovimientoInventario.id_venta == v.id_venta))
    ok(detalles and suma == float(v.total) and peps > 0 and movs == peps,
       f"venta #{v.id_venta} ${float(v.total):.2f} {v.forma_pago}: {len(detalles)} renglón(es), {peps} consumos PEPS, {movs} movimientos")
formas = {v.forma_pago for v in ventas}
ok(formas == {"Efectivo", "Tarjeta externa"}, f"hay ventas en efectivo y con tarjeta: {formas}")

print("== Una sola fuente de datos de prueba")
ok(not (RAIZ / "backend" / "database" / "datos_prueba.sql").exists(), "no existe backend/database/datos_prueba.sql")

db.close()
print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

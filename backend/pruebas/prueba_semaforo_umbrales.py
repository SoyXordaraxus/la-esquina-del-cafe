"""
Prueba de los umbrales del semáforo de inventario (RF 10.1): se clasifica con el porcentaje
SIN redondear (> 120 verde, > 100 amarillo, <= 100 rojo) y se redondea solo para mostrarlo.

Uso (desde backend/):  python3 pruebas/prueba_semaforo_umbrales.py
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_semaforo_umbrales.db"

from services.panel_service import calcular_estado_semaforo  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


CASOS = [
    # actual, mínimo, color esperado, porcentaje mostrado, explicación
    (2500, 2499, "amarillo", 100, "100.04 %: antes se redondeaba a 100 y salía rojo"),
    (3000, 2500, "amarillo", 120, "120 % exacto -> amarillo (no es > 120)"),
    (2500, 2500 / 1.2, "amarillo", 120, "120 % calculado en flotante (2500 / 2083.333…) -> amarillo"),
    (2500, 2079, "verde", 120, "120.25 %: antes se redondeaba a 120 y salía amarillo"),
    (2500, 2083.33, "verde", 120, "120.0002 % (mínimo guardado con 2 decimales) > 120 -> verde"),
    (2500, 2500, "rojo", 100, "100 % exacto -> rojo"),
    (2499, 2500, "rojo", 100, "99.96 % -> rojo"),
    (1253, 1250, "amarillo", 100, "100.24 % -> amarillo aunque se muestre 100 %"),
    (1505, 1250, "verde", 120, "120.4 % -> verde aunque se muestre 120 %"),
    (0, 100, "rojo", 0, "sin existencias -> rojo"),
    # SRS v1.2 (RI 3 / RF 10): con mínimo 0 hay existencias suficientes si hay alguna; sin porcentaje
    (5, 0, "verde", None, "mínimo 0 con existencias -> verde, sin porcentaje (antes rojo 100 %)"),
    (0, 0, "rojo", None, "mínimo 0 sin existencias -> rojo (0 <= 0)"),
]
for actual, minimo, color, mostrado, nota in CASOS:
    r = calcular_estado_semaforo(actual, minimo)
    ok(r["color"] == color and r["porcentaje"] == mostrado,
       f"{actual}/{minimo} -> {r['color']} {r['porcentaje']} % (esperado {color} {mostrado} %): {nota}")
ok(isinstance(calcular_estado_semaforo(2500, 2079)["porcentaje"], int), "el porcentaje mostrado es entero")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

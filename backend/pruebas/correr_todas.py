"""
Ejecuta todas las pruebas automáticas (pruebas/prueba_*.py) y muestra un resumen.

Uso (desde la carpeta del proyecto o desde backend/):
    python3 backend/pruebas/correr_todas.py            # todas
    python3 backend/pruebas/correr_todas.py caja lote  # solo las que contienen esas palabras
    python3 backend/pruebas/correr_todas.py -v         # muestra la salida completa de cada una

Cada prueba corre en su propio proceso con una base SQLite temporal: se ignora
DATABASE_URL para no tocar la base real. Para correrlas contra una base MySQL vacía
de pruebas usa --con-database-url (cada prueba necesita una base vacía distinta,
así que conviene correrlas de una en una).

Termina con código 0 si todas pasan y 1 si alguna falla.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
BACKEND = CARPETA.parent


def main(argv) -> int:
    detallado = "-v" in argv
    con_url = "--con-database-url" in argv
    filtros = [a for a in argv if not a.startswith("-")]

    pruebas = sorted(CARPETA.glob("prueba_*.py"))
    if filtros:
        pruebas = [p for p in pruebas if any(f in p.stem for f in filtros)]
    if not pruebas:
        print("No se encontraron pruebas con ese filtro.")
        return 1

    entorno = dict(os.environ, PYTHONWARNINGS="ignore")
    if not con_url:
        entorno.pop("DATABASE_URL", None)
    # Clave de sesión y código maestro generados por las pruebas: en una carpeta temporal,
    # nunca en backend/.clave_sesion ni backend/.codigo_maestro reales.
    entorno.setdefault("ESQUINA_SECRETOS_DIR", tempfile.mkdtemp(prefix="esquina_secretos_"))

    resultados = []
    inicio_total = time.perf_counter()
    for prueba in pruebas:
        print(f"-> {prueba.name} ...", end=" ", flush=True)
        inicio = time.perf_counter()
        salida = subprocess.run([sys.executable, str(prueba)], cwd=BACKEND, env=entorno,
                                capture_output=True, text=True)
        segundos = time.perf_counter() - inicio
        lineas = salida.stdout.splitlines()
        oks = sum(1 for l in lineas if l.lstrip().startswith("OK "))
        fallas = [l.strip() for l in lineas if l.lstrip().startswith("FALLA ")]
        paso = salida.returncode == 0
        resultados.append((prueba.name, paso, oks, fallas, segundos, salida))
        print(f"{'OK' if paso else 'FALLA'} ({oks} comprobaciones, {segundos:.1f} s)")
        if detallado or not paso:
            for l in lineas:
                if detallado or l.lstrip().startswith("FALLA "):
                    print("     " + l)
            if not paso and not fallas:
                print("     La prueba terminó con error:")
                for l in salida.stderr.strip().splitlines()[-15:]:
                    print("     " + l)

    total = time.perf_counter() - inicio_total
    pasaron = sum(1 for r in resultados if r[1])
    print()
    print("=" * 64)
    print(f"RESUMEN: {pasaron} de {len(resultados)} pruebas en OK · "
          f"{sum(r[2] for r in resultados)} comprobaciones · {total:.1f} s")
    for nombre, paso, oks, fallas, segundos, _ in resultados:
        print(f"  {'OK   ' if paso else 'FALLA'}  {nombre}  ({oks} OK, {len(fallas)} FALLA)")
    print("=" * 64)
    return 0 if pasaron == len(resultados) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

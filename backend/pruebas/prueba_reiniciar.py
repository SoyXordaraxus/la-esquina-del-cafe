"""
Prueba de `preparar.py reiniciar` (./iniciar.sh reiniciar, iniciar.bat sqlite reiniciar).

Crea una base SQLite con datos VIEJOS (el seed anterior: "Leche entera 1 L",
"Café en grano 1 kg", "Azúcar a granel"..., el lote VERIF-2911 y una venta de
verificación) y una carpeta de respaldos con un respaldo ya existente. Comprueba que:
  - sin escribir SI se cancela y no se toca nada,
  - con --sin-confirmar saca el respaldo previo (esquina_antes_de_reiniciar_<fecha>.db,
    con los datos viejos dentro), borra la base, aplica migraciones y corre el seed,
  - después existen el Panqué de mantequilla y sus 4 insumos, ya no existen los
    insumos duplicados, ni el lote VERIF-2911, y hay solo las ventas del seed,
  - los respaldos que ya existían siguen ahí y un segundo reinicio no sobrescribe
    el respaldo anterior.

Uso (desde backend/):  python3 pruebas/prueba_reiniciar.py
Siempre usa SQLite y carpetas temporales (nunca toca backend/esquina.db ni backend/backups).
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
BACKEND = RAIZ / "backend"
sys.path.insert(0, str(BACKEND))
TEMP = Path(tempfile.mkdtemp())
RUTA_BD = TEMP / "esquina.db"
CARPETA_RESPALDOS = TEMP / "backups"
os.environ["DATABASE_URL"] = f"sqlite:///{RUTA_BD}"

from services.contrasenas import hashear  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []
INSUMOS_VIEJOS = ("Leche entera 1 L", "Café en grano 1 kg", "Yogur natural 150 g", "Aceite vegetal 1 L", "Azúcar a granel")
INSUMOS_PANQUE = ("Harina de trigo", "Mantequilla", "Azúcar", "Huevo")


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


def consulta(ruta, sql, *args):
    con = sqlite3.connect(ruta)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def reiniciar(*extra, entrada=""):
    entorno = dict(os.environ, CARPETA_RESPALDO_REINICIO=str(CARPETA_RESPALDOS), PYTHONWARNINGS="ignore")
    return subprocess.run([sys.executable, "preparar.py", "reiniciar", *extra], cwd=BACKEND, env=entorno,
                          input=entrada, capture_output=True, text=True)


def respaldos_previos():
    return sorted(CARPETA_RESPALDOS.glob("esquina_antes_de_reiniciar_*.db"))


# ---------------------------------------------------------------- base con datos viejos
hoy = hoy_local()
con = sqlite3.connect(RUTA_BD)
con.executescript((BACKEND / "pruebas" / "datos" / "esquema_v1_sqlite.sql").read_text(encoding="utf-8"))
con.execute("INSERT INTO usuario (nombre_usuario, correo, contrasena, rol, estado) VALUES ('Admin Viejo', 'admin@viejo.mx', ?, 'Administrador', 'Activo')",
            (hashear("admin123"),))
for nombre in INSUMOS_VIEJOS:
    con.execute("INSERT INTO insumo (nombre, categoria, unidad_medida, unidad_compra, factor_conversion, es_perecedero, minimo_reposicion) "
                "VALUES (?, 'Varios', 'g', 'kg', 1000, 1, 100)", (nombre,))
con.execute("INSERT INTO lote_insumo (id_insumo, cantidad_recibida, cantidad_disponible, costo_unitario, caducidad, numero_factura, estado) "
            "VALUES (1, 1000, 1000, 20, ?, 'VERIF-2911', 'Disponible')", (str(hoy + timedelta(days=30)),))
con.execute("INSERT INTO producto (nombre, categoria, precio_venta, estado) VALUES ('Café americano', 'Bebidas calientes', 35, 'activo')")
for _ in range(7):   # ventas de la verificación (#1 a #7)
    con.execute("INSERT INTO venta (id_usuario, total, forma_pago, monto_recibido, cambio) VALUES (1, 35, 'Efectivo', 50, 15)")
con.commit()
con.close()

CARPETA_RESPALDOS.mkdir()
EXISTENTE = CARPETA_RESPALDOS / "respaldo_manual_20261101_120000.sql"
EXISTENTE.write_text("-- respaldo que ya existía\n", encoding="utf-8")
OTRO = CARPETA_RESPALDOS / "mysql_antes_de_reset.sql"
OTRO.write_text("-- otro respaldo\n", encoding="utf-8")

# ---------------------------------------------------------------- sin confirmar
print("== Sin escribir SI se cancela")
salida = reiniciar(entrada="no\n")
ok(salida.returncode != 0 and "cancelado" in salida.stdout.lower(), "responder «no» cancela el reinicio")
ok(not respaldos_previos(), "cancelado: no se generó respaldo")
nombres = {n for (n,) in consulta(RUTA_BD, "SELECT nombre FROM insumo")}
ok("Leche entera 1 L" in nombres, "cancelado: la base conserva sus datos")
salida = reiniciar(entrada="")
ok(salida.returncode != 0 and "Leche entera 1 L" in {n for (n,) in consulta(RUTA_BD, "SELECT nombre FROM insumo")},
   "sin respuesta (stdin vacío) también se cancela")

# ---------------------------------------------------------------- reinicio
print("== reiniciar --sin-confirmar sobre la base vieja")
salida = reiniciar("--sin-confirmar")
ok(salida.returncode == 0, f"termina bien: {salida.stdout.strip().splitlines()[-1:] or salida.stderr[-400:]}")
previos = respaldos_previos()
ok(len(previos) == 1, f"se creó el respaldo previo: {[p.name for p in previos]}")
if previos:
    viejos_en_respaldo = {n for (n,) in consulta(previos[0], "SELECT nombre FROM insumo")}
    ok(set(INSUMOS_VIEJOS) <= viejos_en_respaldo, "el respaldo previo contiene los datos viejos")
ok(EXISTENTE.exists() and OTRO.exists(), "los respaldos que ya existían siguen en la carpeta")

insumos = {n: u for (n, u) in consulta(RUTA_BD, "SELECT nombre, unidad_medida FROM insumo")}
for viejo in INSUMOS_VIEJOS:
    ok(viejo not in insumos, f"ya no existe «{viejo}»")
panque = consulta(RUTA_BD, "SELECT id_producto, precio_venta FROM producto WHERE nombre = 'Panqué de mantequilla'")
ok(len(panque) == 1 and float(panque[0][1]) == 35.0, "existe «Panqué de mantequilla» a $35.00")
ok(all(n in insumos for n in INSUMOS_PANQUE), f"existen sus 4 insumos: {[n for n in INSUMOS_PANQUE if n not in insumos]} faltan")
if panque:
    receta = {n for (n,) in consulta(RUTA_BD, "SELECT i.nombre FROM receta r JOIN insumo i ON i.id_insumo = r.id_insumo "
                                              "WHERE r.id_producto = ?", panque[0][0])}
    ok(receta == set(INSUMOS_PANQUE), f"la receta del Panqué usa esos 4 insumos: {sorted(receta)}")
ok(not consulta(RUTA_BD, "SELECT 1 FROM lote_insumo WHERE numero_factura = 'VERIF-2911'"), "ya no existe el lote VERIF-2911")
ventas = consulta(RUTA_BD, "SELECT COUNT(*) FROM venta")[0][0]
ok(2 <= ventas <= 3, f"solo quedan las ventas del seed: {ventas}")
estados = {e for (e,) in consulta(RUTA_BD, "SELECT DISTINCT estado FROM lote_insumo")}
ok("Disponible" not in estados, f"esquema al día (estados de lote: {sorted(estados)})")

# ---------------------------------------------------------------- segundo reinicio
print("== Un segundo reinicio no sobrescribe respaldos")
salida = reiniciar("--sin-confirmar")
ok(salida.returncode == 0, "el segundo reinicio termina bien")
ok(len(respaldos_previos()) == 2 and all(p.exists() for p in previos), f"hay 2 respaldos previos distintos: {[p.name for p in respaldos_previos()]}")
ok(EXISTENTE.exists() and OTRO.exists(), "los respaldos que ya existían siguen en la carpeta")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba de las migraciones ligeras (Fase 0, punto 0.5) sobre una base YA EXISTENTE.

Crea una base SQLite con el esquema original (pruebas/datos/esquema_v1_sqlite.sql, el
estructura.sql anterior a las correcciones), le carga datos "viejos" y comprueba que:
  - aplicar_migraciones() deja la base al día y la segunda vez no cambia nada,
  - preparar.py bd (iniciar.bat) aplica las migraciones sobre una base existente,
  - el sistema funciona con la base migrada (login, lotes, cobro).

Cada fase agrega aquí la comprobación de su cambio de esquema.

Uso (desde backend/):  python3 pruebas/prueba_migraciones.py
Siempre usa SQLite temporal (la versión MySQL de cada paso está en migraciones.py).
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
RUTA_BD = Path(tempfile.mkdtemp()) / "base_existente.db"
os.environ["DATABASE_URL"] = f"sqlite:///{RUTA_BD}"

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


# ---------------------------------------------------------------- base "vieja"
from services.contrasenas import hashear  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

hoy = hoy_local()
con = sqlite3.connect(RUTA_BD)
con.executescript((BACKEND / "pruebas" / "datos" / "esquema_v1_sqlite.sql").read_text(encoding="utf-8"))
con.execute("INSERT INTO usuario (nombre_usuario, correo, contrasena, rol, estado) VALUES (?, ?, ?, 'Administrador', 'Activo')",
            ("Admin Viejo", "admin@viejo.mx", hashear("admin123")))
con.execute("INSERT INTO usuario (nombre_usuario, correo, contrasena, rol, estado) VALUES (?, ?, ?, 'Cajero', 'Activo')",
            ("Cajero Viejo", "cajero@viejo.mx", hashear("cajero123")))
con.execute("INSERT INTO insumo (nombre, categoria, unidad_medida, unidad_compra, factor_conversion, es_perecedero, minimo_reposicion) "
            "VALUES ('Café molido', 'Café', 'g', 'kg', 1000, 0, 100)")
con.execute("INSERT INTO lote_insumo (id_insumo, cantidad_recibida, cantidad_disponible, costo_unitario, caducidad, numero_factura, estado) "
            "VALUES (1, 1000, 1000, 350, ?, 'LE-001', 'Disponible')", (str(hoy + timedelta(days=30)),))
con.execute("INSERT INTO lote_insumo (id_insumo, cantidad_recibida, cantidad_disponible, costo_unitario, caducidad, numero_factura, estado) "
            "VALUES (1, 500, 0, 350, ?, NULL, 'Agotado')", (str(hoy + timedelta(days=10)),))
con.execute("INSERT INTO producto (nombre, categoria, precio_venta, estado) VALUES ('Café americano', 'Bebidas calientes', 35, 'activo')")
con.execute("INSERT INTO receta (id_producto, id_insumo, cantidad_necesaria) VALUES (1, 1, 18)")
con.execute("INSERT INTO bitacora (id_usuario, accion, detalle) VALUES (1, 'SISTEMA_INICIALIZADO', 'Base anterior')")
con.commit()
con.close()

# ---------------------------------------------------------------- migración
from database import engine  # noqa: E402
from migraciones import aplicar_migraciones  # noqa: E402

print("== aplicar_migraciones() sobre la base existente")
primera = aplicar_migraciones(engine)
ok(bool(primera.aplicados), f"la primera vez aplica cambios: {primera.aplicados}")
segunda = aplicar_migraciones(engine)
ok(segunda.aplicados == [], f"la segunda vez no cambia nada (idempotente): {segunda.aplicados}")


def consulta(sql, *args):
    with sqlite3.connect(RUTA_BD) as c:
        return c.execute(sql, args).fetchall()


print("== 0.1 Estados de lote")
ok(consulta("SELECT estado FROM lote_insumo ORDER BY id_lote") == [("Vigente",), ("Agotado",)],
   f"'Disponible' -> 'Vigente'; 'Agotado' se conserva: {consulta('SELECT estado FROM lote_insumo ORDER BY id_lote')}")
ok(consulta("SELECT count(*) FROM lote_insumo WHERE estado = 'Disponible'") == [(0,)], "ya no quedan lotes 'Disponible'")

print("== CP-FUN-04 codigo_lote")
ok(consulta("SELECT codigo_lote FROM lote_insumo ORDER BY id_lote") == [("LE-001",), ("L-2",)],
   f"lotes existentes: código tomado de la factura o L-{{id}}: {consulta('SELECT codigo_lote FROM lote_insumo ORDER BY id_lote')}")
indices = [n for (n,) in consulta("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'lote_insumo'")]
ok("uq_lote_insumo_codigo" in indices, "índice único (id_insumo, codigo_lote)")
try:
    with sqlite3.connect(RUTA_BD) as c_:
        c_.execute("INSERT INTO lote_insumo (id_insumo, codigo_lote, cantidad_recibida, cantidad_disponible, costo_unitario, estado) "
                   "VALUES (1, 'LE-001', 1, 1, 1, 'Vigente')")
    ok(False, "la base migrada rechaza un lote repetido para el mismo insumo")
except sqlite3.IntegrityError:
    ok(True, "la base migrada rechaza un lote repetido para el mismo insumo")

print("== CP-IMP-03 triggers de la bitácora")
triggers = {n for (n,) in consulta("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'bitacora'")}
ok({"trg_bitacora_no_update", "trg_bitacora_no_delete"} <= triggers, f"la base existente recibe los triggers: {sorted(triggers)}")
try:
    with sqlite3.connect(RUTA_BD) as c_:
        c_.execute("DELETE FROM bitacora")
    ok(False, "la bitácora migrada no se puede borrar")
except sqlite3.IntegrityError as e:
    ok("solo lectura" in str(e), f"la bitácora migrada no se puede borrar: {e}")

print("== CP-FUN-18 devoluciones y corte de caja")
def columnas(tabla):
    return {fila[1] for fila in consulta(f"PRAGMA table_info({tabla})")}
ok("cantidad_devuelta" in columnas("detalle_venta") and "total_devuelto" in columnas("venta"),
   "detalle_venta.cantidad_devuelta y venta.total_devuelto agregadas")
ok({"fecha_corte", "ventas_efectivo", "cancelaciones_efectivo", "devoluciones_efectivo"} <= columnas("corte_caja"),
   "corte_caja con fecha y desglose del efectivo")

print("== CP-FUN-01 correo opcional")
info = {fila[1]: fila for fila in consulta("PRAGMA table_info(usuario)")}
ok(info["correo"][3] == 0, "usuario.correo ya acepta NULL (tabla reconstruida en SQLite)")
ok(consulta("SELECT id_usuario, nombre_usuario, correo FROM usuario ORDER BY id_usuario")
   == [(1, "Admin Viejo", "admin@viejo.mx"), (2, "Cajero Viejo", "cajero@viejo.mx")], "se conservan los usuarios y sus ids")
ok(consulta("SELECT count(*) FROM bitacora WHERE id_usuario = 1") == [(1,)], "la bitácora sigue apuntando a sus usuarios")
try:
    with sqlite3.connect(RUTA_BD) as c_:
        c_.execute("INSERT INTO usuario (nombre_usuario, correo, contrasena, rol) VALUES ('Repetido', 'admin@viejo.mx', 'x', 'Cajero')")
    ok(False, "el correo sigue siendo único")
except sqlite3.IntegrityError:
    ok(True, "el correo sigue siendo único")

print("== preparar.py bd (iniciar.bat) sobre una base existente")
salida = subprocess.run([sys.executable, "preparar.py", "bd"], cwd=BACKEND, capture_output=True, text=True,
                        env={**os.environ, "DATABASE_URL": f"sqlite:///{RUTA_BD}"})
ok(salida.returncode == 0 and "Usando base SQLite existente" in salida.stdout,
   f"preparar.py bd termina bien: {salida.stdout.strip().splitlines()[-1:] or salida.stderr[-300:]}")
ok("Migración:" not in salida.stdout, "preparar.py no repite migraciones ya aplicadas")

print("== El sistema funciona con la base migrada")
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402
from services import respaldos  # noqa: E402

respaldos.CARPETA_BACKUPS = Path(tempfile.mkdtemp())   # el arranque/cierre no toca backend/backups
respaldos.ARCHIVO_CONFIG = respaldos.CARPETA_BACKUPS / ".config_respaldos.json"   # ni la configuración real

with TestClient(app) as c:    # con "with" corre el arranque (main.py aplica migraciones otra vez)
    r = c.post("/api/auth/login", json={"usuario": "admin@viejo.mx", "contrasena": "admin123"})
    ok(r.status_code == 200, f"login con un usuario de la base anterior -> {r.status_code}")
    A = {"Authorization": f"Bearer {r.json().get('token')}"}
    lotes = c.get("/api/almacen/lotes", headers=A).json()["lotes"]
    ok([l["estado"] for l in lotes if l["cantidad_disponible"] > 0] == ["Vigente"], "Recepción/Caducidades listan el lote como Vigente")
    r = c.post("/api/ventas/cobrar", headers=A, json={"forma_pago": "Efectivo", "monto_recibido": 35,
                                                     "detalles": [{"id_producto": 1, "cantidad": 1}]})
    ok(r.status_code == 201, f"se puede cobrar con los lotes migrados -> {r.status_code}")
    ok(consulta("SELECT cantidad_disponible FROM lote_insumo WHERE id_lote = 1") == [(982,)], "PEPS descuenta 18 g del lote migrado")
    id_venta = r.json()["id_venta"]
    id_det = c.get(f"/api/ventas/{id_venta}", headers=A).json()["detalles"][0]["id_detalle"]
    r = c.post(f"/api/ventas/{id_venta}/devolver", headers=A, json={"motivo": "Devolución del cliente",
                                                                   "renglones": [{"id_detalle": id_det, "cantidad": 1}]})
    ok(r.status_code == 200 and r.json()["estado"] == "devuelta", f"devolución sobre la base migrada -> {r.status_code}")
    r = c.post("/api/ventas/corte/cerrar", headers=A, json={"efectivo_fisico": 0})
    ok(r.status_code == 200 and r.json()["cerrado"]["diferencia"] == 0, "corte de caja sobre la base migrada")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba: RF 6 (SRS v1.2) — control de caducidades al iniciar y una vez al día.

"El sistema debe evaluar la fecha de caducidad de todos los lotes Vigente con fecha de
caducidad una vez al día y cada vez que el sistema se inicia.
 CA1: un lote cambia a Caducado cuando la fecha actual es posterior a su caducidad;
 si caduca hoy sigue Vigente todo el día."

  - Al arrancar (startup de main.py) los lotes vencidos pasan a Caducado sin que nadie abra
    ninguna pantalla; el que caduca hoy sigue Vigente.
  - Al cambiar el día del negocio la revisión diaria vuelve a correr; el mismo día no se repite.
  - La bitácora registra cuántos lotes pasaron a Caducado (solo si fueron > 0), sin términos técnicos.
  - El hilo diario se detiene en el shutdown.

Uso (desde backend/):  python3 pruebas/prueba_caducidades_programadas.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import os
import re
import sys
import tempfile
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_caducidades_programadas.db"
# Que el respaldo diario no corra durante la prueba (hora 23:59 y carpeta temporal)
os.environ["HORA_RESPALDO"] = "23:59"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Bitacora, Insumo, LoteInsumo  # noqa: E402
from services import respaldos, revision_caducidades, tiempo  # noqa: E402

respaldos.CARPETA_BACKUPS = Path(tempfile.mkdtemp())
respaldos.ARCHIVO_CONFIG = respaldos.CARPETA_BACKUPS / ".config_respaldos.json"   # nunca la configuración real

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


def poner_dia(dia, hhmm="09:00"):
    h, m = map(int, hhmm.split(":"))
    local = datetime.combine(dia, time(h, m), tzinfo=tiempo.ZONA_NEGOCIO)
    utc = local.astimezone(timezone.utc)
    tiempo._reloj = lambda: utc


def estado(id_lote):
    with SessionLocal() as db:
        return db.get(LoteInsumo, id_lote).estado


def registros_bitacora():
    with SessionLocal() as db:
        return [b.detalle for b in db.query(Bitacora).filter(Bitacora.accion == revision_caducidades.ACCION_BITACORA)
                .order_by(Bitacora.id_bitacora)]


seed.poblar_base(con_ventas=False)
HOY = tiempo.hoy_local()
poner_dia(HOY, "09:00")

# Lotes de prueba: vencidos ayer (2, aún Vigente), caduca hoy, caduca mañana, sin caducidad
with SessionLocal() as db:
    ins = db.query(Insumo).filter(Insumo.nombre == "Café molido").first()

    def nuevo(codigo, caducidad):
        l = LoteInsumo(id_insumo=ins.id_insumo, cantidad_recibida=100, cantidad_disponible=100, costo_unitario=1,
                       caducidad=caducidad, estado="Vigente", codigo_lote=codigo)
        db.add(l)
        db.flush()
        return l.id_lote

    AYER_1 = nuevo("PRB-AYER-1", HOY - timedelta(days=1))
    AYER_2 = nuevo("PRB-AYER-2", HOY - timedelta(days=5))
    HOY_L = nuevo("PRB-HOY", HOY)
    MANANA = nuevo("PRB-MANANA", HOY + timedelta(days=1))
    SIN_CAD = nuevo("PRB-SINCAD", None)
    db.commit()

ok(estado(AYER_1) == "Vigente" and estado(AYER_2) == "Vigente", "antes de arrancar los lotes vencidos siguen 'Vigente'")

print("== Al iniciar el sistema")
with TestClient(app):     # con "with" corren startup y shutdown
    ok(estado(AYER_1) == "Caducado" and estado(AYER_2) == "Caducado",
       "al arrancar los lotes vencidos pasan a Caducado (sin abrir ninguna pantalla)")
    ok(estado(HOY_L) == "Vigente", "CA1: el lote que caduca hoy sigue Vigente")
    ok(estado(MANANA) == "Vigente" and estado(SIN_CAD) == "Vigente", "los demás siguen Vigente")
    b = registros_bitacora()
    ok(b == ["Revisión de caducidades: 2 lotes pasaron a Caducado."], f"bitácora con cuántos lotes caducaron: {b}")
    ok(revision_caducidades.programador_activo(), "la revisión diaria queda programada (hilo activo)")

    print("== Mismo día: no se repite")
    poner_dia(HOY, "23:59")
    ok(revision_caducidades.revisar_si_cambio_el_dia() is None, "a las 23:59 del mismo día no se vuelve a revisar")
    ok(estado(HOY_L) == "Vigente", "CA1: el lote de hoy sigue Vigente todo el día (23:59)")

    print("== Día siguiente")
    poner_dia(HOY + timedelta(days=1), "00:01")
    ok(revision_caducidades.revisar_si_cambio_el_dia() == 1, "al cambiar el día corre la revisión diaria")
    ok(estado(HOY_L) == "Caducado", "CA1: al día siguiente el lote de ayer pasa a Caducado")
    ok(estado(MANANA) == "Vigente", "el que caduca 'hoy' (nuevo día) sigue Vigente")
    b = registros_bitacora()
    ok(b[-1] == "Revisión de caducidades: 1 lote pasó a Caducado." and len(b) == 2, f"bitácora en singular: {b}")
    ok(revision_caducidades.revisar_si_cambio_el_dia() is None, "el mismo día ya no se repite")

    print("== Sin lotes vencidos no se escribe en la bitácora")
    poner_dia(HOY + timedelta(days=1), "12:00")
    ok(revision_caducidades.revisar_caducidades() == 0, "revisión sin cambios -> 0")
    ok(len(registros_bitacora()) == 2, "no se agregó registro a la bitácora con 0 lotes")

ok(not revision_caducidades.programador_activo(), "el hilo diario se detiene en el shutdown")

print("== Texto sin términos técnicos (RNF 4)")
PROHIBIDOS = re.compile(r"\b(tablas?|campos?|consultas?|consultar|llaves?|índices?|indices?)\b", re.I)
for n in (1, 3):
    ok(not PROHIBIDOS.search(revision_caducidades.texto_bitacora(n)), f"texto de bitácora ({n}) sin términos técnicos")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

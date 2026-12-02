"""
RF 6 — Revisión programada de caducidades.

"El sistema debe evaluar la fecha de caducidad de todos los lotes Vigente con fecha de
caducidad una vez al día y cada vez que el sistema se inicia."

  - revisar_caducidades(): abre su propia sesión, pasa a Caducado los lotes vencidos
    (inventario_service.sincronizar_caducidades) y, si cambió alguno, lo deja en la bitácora.
    Un lote que caduca hoy sigue Vigente todo el día (se compara con caducidad < hoy).
  - main.py la llama al arrancar (después de las migraciones) y arranca un hilo daemon que la
    vuelve a correr una vez por día del negocio (services/tiempo.hoy_local). El hilo se detiene
    en el shutdown, igual que el programador de respaldos.

Nunca lanza excepción: los errores van al log.
"""
import logging
import threading
from datetime import date
from typing import Optional

from database import SessionLocal
from services import tiempo
from services.bitacora import registrar_bitacora
from services.inventario_service import sincronizar_caducidades
from services.respaldos import primer_admin

logger = logging.getLogger("esquina.caducidades")

INTERVALO_REVISION = 60          # segundos entre revisiones del hilo (¿ya cambió el día?)
ACCION_BITACORA = "LOTES_CADUCADOS"

_candado = threading.Lock()
_detener = threading.Event()
_hilo: Optional[threading.Thread] = None
_ultimo_dia: Optional[date] = None   # último día del negocio en que se hizo la revisión


def texto_bitacora(cantidad: int) -> str:
    """Texto sin términos técnicos (RNF 4)."""
    if cantidad == 1:
        return "Revisión de caducidades: 1 lote pasó a Caducado."
    return f"Revisión de caducidades: {cantidad} lotes pasaron a Caducado."


def revisar_caducidades() -> Optional[int]:
    """
    Revisa todos los lotes con caducidad. Regresa cuántos pasaron a Caducado,
    o None si la revisión falló. Registra en la bitácora solo si fueron más de 0.
    """
    global _ultimo_dia
    with _candado:
        hoy = tiempo.hoy_local()
        db = SessionLocal()
        try:
            cambiados = sincronizar_caducidades(db, hoy)
            _ultimo_dia = hoy
            if cambiados > 0:
                admin = primer_admin(db)
                if admin is None:
                    logger.warning("Revisión de caducidades: %d lote(s) a Caducado; sin Administrador para la bitácora.",
                                   cambiados)
                else:
                    registrar_bitacora(db, admin.id_usuario, ACCION_BITACORA, texto_bitacora(cambiados))
                    db.commit()
                logger.info("Revisión de caducidades: %d lote(s) pasaron a Caducado.", cambiados)
            return cambiados
        except Exception:
            logger.exception("No se pudo revisar las caducidades de los lotes")
            try:
                db.rollback()
            except Exception:
                pass
            return None
        finally:
            db.close()


def revisar_si_cambio_el_dia() -> Optional[int]:
    """Corre la revisión solo si hoy (día del negocio) todavía no se ha hecho."""
    if _ultimo_dia == tiempo.hoy_local():
        return None
    return revisar_caducidades()


def _ciclo():
    while not _detener.wait(INTERVALO_REVISION):
        try:
            revisar_si_cambio_el_dia()
        except Exception:      # revisar_caducidades ya atrapa todo; esto es por si acaso
            logger.exception("Error inesperado en la revisión diaria de caducidades")


def iniciar_programador() -> None:
    """Arranca el hilo daemon (una vez por proceso). La revisión del arranque la hace main.py."""
    global _hilo
    if _hilo is not None and _hilo.is_alive():
        return
    _detener.clear()
    _hilo = threading.Thread(target=_ciclo, name="revision-caducidades", daemon=True)
    _hilo.start()


def detener_programador() -> None:
    _detener.set()


def programador_activo() -> bool:
    return _hilo is not None and _hilo.is_alive() and not _detener.is_set()

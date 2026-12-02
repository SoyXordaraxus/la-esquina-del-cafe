"""
Respaldos de la base de datos (RF 21).

  - generar_respaldo(): volcado .sql en backups/ (MySQL o SQLite), copia a la unidad
    externa si está configurada y retención de 30 días en ambas carpetas.
  - Respaldo diario programado: un hilo daemon revisa cada minuto cuál fue el
    último horario programado que ya pasó (hoy a la hora si ya pasó; si no, ayer a
    la hora) y, si no existe un respaldo diario generado desde ese momento, lo
    genera. La misma revisión, hecha al arrancar, recupera el diario perdido
    aunque la laptop haya estado apagada a la hora programada (incluso al día
    siguiente, antes de la hora).
  - No se duplica el diario aunque haya varios procesos (uvicorn --reload,
    reinicios): se verifica por nombre (respaldo_diario_AAAAMMDD_HHMMSS.sql) dentro
    de un candado de hilo + candado de archivo (backups/.respaldo_diario.lock).
  - Respaldo al cerrar (auto_cierre): respaldo_al_cerrar() lo genera una sola vez
    por proceso. Lo llama el evento shutdown y, en Windows, también el manejador de
    consola (cerrar la ventana con la X, cerrar sesión o apagar), que mata el
    proceso sin pasar por shutdown.

Configuración (se lee en cada uso). Prioridad: lo guardado desde la pantalla
Respaldos (backend/.config_respaldos.json, archivo local que no se sube al
repositorio) > variable de entorno > valor por omisión.
  hora          / HORA_RESPALDO          HH:MM, hora del negocio. Por omisión 23:00.
  ruta_externa  / RUTA_RESPALDO_EXTERNO  Carpeta de la unidad externa (debe existir), p. ej.
                                         E:\\RespaldosCafe o /media/usb/respaldos.
"""
import json
import logging
import os
import re
import shutil
import threading
import time as _time
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from database import SessionLocal, engine
from models import Usuario
from services import tiempo
from services.bitacora import registrar_bitacora
from services.errores import DatosInvalidos, ErrorInterno, ErrorNegocio, NoEncontrado

logger = logging.getLogger("esquina.respaldos")

CARPETA_BACKUPS = Path(__file__).resolve().parent.parent / "backups"
ARCHIVO_CONFIG = Path(__file__).resolve().parent.parent / ".config_respaldos.json"
PATRON_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_RUTA = 255
DIAS_RETENCION = 30
HORA_POR_OMISION = "23:00"
TIPOS = {"manual", "diario", "auto_cierre"}
ETIQUETAS_TIPO = {
    "manual": "Manual",
    "diario": "Automático diario",
    "auto_cierre": "Al cerrar el sistema",
}
INICIAL_TIPO = {"manual": "M", "diario": "D", "auto_cierre": "C"}
PATRON_NOMBRE = re.compile(r"^respaldo_(?P<tipo>.+)_(?P<fecha>\d{8})_(?P<hora>\d{6})\.sql$")
INTERVALO_REVISION = 60          # segundos entre revisiones del hilo
CANDADO_VENCIDO = 15 * 60        # un candado de archivo más viejo se considera abandonado

_candado_hilo = threading.Lock()
_candado_cierre = threading.Lock()
_cierre_hecho = False            # "ya se respaldó al cerrar" en este proceso
_detener = threading.Event()
_hilo: Optional[threading.Thread] = None


# ---------------------------------------------------------
# Configuración
# ---------------------------------------------------------
def leer_config() -> dict:
    """Configuración guardada desde la pantalla (o {} si no hay archivo o está dañado)."""
    try:
        datos = json.loads(ARCHIVO_CONFIG.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("No se pudo leer %s; se usan las variables de entorno.", ARCHIVO_CONFIG)
        return {}


def _guardar_config(**cambios) -> None:
    datos = leer_config()
    datos.update(cambios)
    ARCHIVO_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    temporal = ARCHIVO_CONFIG.with_name(ARCHIVO_CONFIG.name + ".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporal, ARCHIVO_CONFIG)      # escritura atómica


def _hora_valida(valor) -> Optional[time]:
    if isinstance(valor, str) and PATRON_HORA.match(valor.strip()):
        return datetime.strptime(valor.strip(), "%H:%M").time()
    return None


def hora_programada() -> time:
    """Prioridad: hora guardada desde la pantalla > HORA_RESPALDO > 23:00."""
    guardada = _hora_valida(leer_config().get("hora"))
    if guardada is not None:
        return guardada
    valor = (os.getenv("HORA_RESPALDO") or HORA_POR_OMISION).strip()
    try:
        return datetime.strptime(valor, "%H:%M").time()
    except ValueError:
        logger.warning("HORA_RESPALDO=%r no es válida (formato HH:MM); se usa %s.", valor, HORA_POR_OMISION)
        return datetime.strptime(HORA_POR_OMISION, "%H:%M").time()


def carpeta_externa() -> Optional[Path]:
    """
    Ruta configurada (exista o no) o None si no hay ninguna.
    Prioridad: ruta guardada desde la pantalla (aunque sea vacía = sin unidad) > RUTA_RESPALDO_EXTERNO.
    """
    config = leer_config()
    if isinstance(config.get("ruta_externa"), str):
        valor = config["ruta_externa"].strip()
    else:
        valor = (os.getenv("RUTA_RESPALDO_EXTERNO") or "").strip()
    return Path(valor) if valor else None


def estado_externa() -> dict:
    """estado: 'conectada' | 'no_configurada' | 'no_disponible'."""
    ruta = carpeta_externa()
    if ruta is None:
        return {"estado": "no_configurada", "ruta": None, "texto": "No configurada"}
    if ruta.is_dir():
        return {"estado": "conectada", "ruta": str(ruta), "texto": f"Conectada: {ruta}"}
    return {"estado": "no_disponible", "ruta": str(ruta), "texto": "No disponible"}


def primer_admin(db: Session) -> Optional[Usuario]:
    return (
        db.query(Usuario)
        .filter(func.lower(Usuario.rol).like("%admin%"))
        .order_by(Usuario.id_usuario.asc())
        .first()
    )


# ---------------------------------------------------------
# Nombres, listado y retención
# ---------------------------------------------------------
def info_nombre(nombre: str) -> Optional[dict]:
    """respaldo_<tipo>_<AAAAMMDD>_<HHMMSS>.sql -> {tipo, fecha (hora del negocio)}."""
    m = PATRON_NOMBRE.match(nombre)
    if not m:
        return None
    try:
        fecha = datetime.strptime(m["fecha"] + m["hora"], "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return {"tipo": m["tipo"], "fecha": fecha}


def folio(nombre: str) -> str:
    """
    Folio fijo derivado del nombre del archivo (no de su posición en la lista):
    respaldo_manual_20261122_171105.sql -> BKP-20261122-171105-M.
    Es único porque el nombre del archivo lo es (tipo + fecha y hora): lleva
    segundos (en un minuto puede haber varios cierres seguidos con --reload) y la
    inicial del tipo (M manual, D diario, C al cerrar), por si dos respaldos de
    distinto tipo caen en el mismo segundo. Nombres fuera del patrón: BKP-<nombre>.
    """
    m = PATRON_NOMBRE.match(nombre)
    if m:
        return f"BKP-{m['fecha']}-{m['hora']}-{INICIAL_TIPO.get(m['tipo'], m['tipo'][:1].upper())}"
    return f"BKP-{Path(nombre).stem}"


def etiqueta_tipo(tipo: str) -> str:
    return ETIQUETAS_TIPO.get(tipo, tipo.replace("_", " ").capitalize())


def archivos_locales() -> list:
    """Respaldos locales, del más reciente al más antiguo."""
    if not CARPETA_BACKUPS.is_dir():
        return []

    def clave(p: Path):
        info = info_nombre(p.name)
        return info["fecha"].timestamp() if info else p.stat().st_mtime

    return sorted(CARPETA_BACKUPS.glob("respaldo_*.sql"), key=clave, reverse=True)


def limpiar_antiguos(carpeta: Path, dias: int = DIAS_RETENCION) -> int:
    """Borra respaldo_*.sql con más de `dias` días (por fecha de modificación)."""
    if carpeta is None or not carpeta.is_dir():
        return 0
    limite = tiempo._reloj().timestamp() - dias * 86400
    borrados = 0
    for archivo in carpeta.glob("respaldo_*.sql"):
        try:
            if archivo.stat().st_mtime < limite:
                archivo.unlink(missing_ok=True)
                borrados += 1
        except OSError:
            logger.warning("No se pudo revisar/borrar el respaldo antiguo %s", archivo)
    return borrados


def esta_en_externa(nombre: str) -> bool:
    ext = estado_externa()
    return ext["estado"] == "conectada" and (Path(ext["ruta"]) / nombre).is_file()


def diario_de(dia: date) -> Optional[Path]:
    """Respaldo diario ya generado ese día (fecha del negocio), si existe."""
    if not CARPETA_BACKUPS.is_dir():
        return None
    encontrados = sorted(CARPETA_BACKUPS.glob(f"respaldo_diario_{dia.strftime('%Y%m%d')}_*.sql"))
    return encontrados[-1] if encontrados else None


def ultimo_diario() -> Optional[Path]:
    for p in archivos_locales():
        info = info_nombre(p.name)
        if info and info["tipo"] == "diario":
            return p
    return None


def ultimo_programado(ahora: Optional[datetime] = None) -> datetime:
    """Último horario programado que ya pasó: hoy a la hora si ya pasó; si no, ayer a la hora."""
    ahora = (ahora or tiempo.ahora_local()).replace(tzinfo=None)
    hoy_programado = datetime.combine(ahora.date(), hora_programada())
    return hoy_programado if ahora >= hoy_programado else hoy_programado - timedelta(days=1)


def diario_desde(momento: datetime) -> Optional[Path]:
    """Respaldo diario generado en `momento` o después (hora del negocio, naive), si existe."""
    for p in archivos_locales():
        info = info_nombre(p.name)
        if info and info["tipo"] == "diario" and info["fecha"] >= momento:
            return p
    return None


def diario_pendiente(ahora: Optional[datetime] = None) -> bool:
    """True si no hay diario generado desde el último horario programado (perdido o por hacer)."""
    return diario_desde(ultimo_programado(ahora)) is None


def proximo_respaldo(ahora: Optional[datetime] = None) -> datetime:
    """Siguiente ejecución del diario (hora del negocio, naive)."""
    ahora = (ahora or tiempo.ahora_local()).replace(tzinfo=None)
    if diario_pendiente(ahora):
        return ahora.replace(second=0, microsecond=0)   # perdido/vencido: se ejecuta en la siguiente revisión
    return ultimo_programado(ahora) + timedelta(days=1)


# ---------------------------------------------------------
# Generación
# ---------------------------------------------------------
def _sql_valor(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return str(v)
    esc = str(v).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{esc}'"


def _volcado_mysql() -> list:
    lineas = ["SET FOREIGN_KEY_CHECKS=0;\n"]
    with engine.connect() as conn:
        tablas = [row[0] for row in conn.execute(text("SHOW TABLES")).fetchall()]
        for tabla in tablas:
            create_sql = conn.execute(text(f"SHOW CREATE TABLE `{tabla}`")).fetchone()[1]
            lineas.append(f"DROP TABLE IF EXISTS `{tabla}`;")
            lineas.append(f"{create_sql};\n")

            resultado = conn.execute(text(f"SELECT * FROM `{tabla}`"))
            nombres_cols = ", ".join(f"`{c}`" for c in resultado.keys())
            filas = resultado.fetchall()
            for fila in filas:
                vals = ", ".join(_sql_valor(v) for v in fila)
                lineas.append(f"INSERT INTO `{tabla}` ({nombres_cols}) VALUES ({vals});")
            if filas:
                lineas.append("")
    lineas.append("SET FOREIGN_KEY_CHECKS=1;\n")
    return lineas


def _volcado_sqlite() -> list:
    # sqlite3 trae su propio volcado SQL (esquema + datos) desde sqlite_master
    crudo = engine.raw_connection()
    try:
        return list(crudo.driver_connection.iterdump())
    finally:
        crudo.close()


def _copiar_a_externa(ruta: Path) -> dict:
    """Copia el respaldo a la unidad externa. Nunca lanza excepción."""
    ext = estado_externa()
    if ext["estado"] == "no_configurada":
        logger.info("Respaldo %s solo local: RUTA_RESPALDO_EXTERNO no está configurada.", ruta.name)
        return {"externo": False, "aviso": "Unidad externa no configurada: el respaldo quedó solo en local."}
    if ext["estado"] == "no_disponible":
        aviso = f"Unidad externa no disponible ({ext['ruta']}): el respaldo quedó solo en local."
        logger.warning(aviso)
        return {"externo": False, "aviso": aviso, "registrar": True}
    destino = Path(ext["ruta"])
    try:
        shutil.copy2(ruta, destino / ruta.name)   # copy2 conserva la fecha (retención)
        limpiar_antiguos(destino)
        return {"externo": True, "aviso": None}
    except OSError as e:
        aviso = f"No se pudo copiar a la unidad externa ({destino}): {e}"
        logger.warning(aviso)
        return {"externo": False, "aviso": aviso[:255], "registrar": True}


def escribir_volcado(ruta: Path, tipo: str) -> Path:
    """
    Escribe en `ruta` el volcado .sql (esquema + datos) de la base actual, con el
    encabezado de siempre. No registra en bitácora ni aplica la retención: lo usan
    generar_respaldo() y preparar.py reiniciar (respaldo previo al reinicio).
    """
    motor = engine.dialect.name
    if motor == "mysql":
        cuerpo = _volcado_mysql()
    elif motor == "sqlite":
        cuerpo = _volcado_sqlite()
    else:
        raise ErrorInterno(f"Respaldo no soportado para el motor {motor}.")

    lineas = [
        "-- Respaldo Local La Esquina del Cafe",
        f"-- Generado: {tiempo.ahora_local().isoformat(timespec='seconds')}",
        f"-- Tipo: {tipo}",
        f"-- Motor: {motor}\n",
        *cuerpo,
    ]
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("\n".join(lineas), encoding="utf-8")
    return ruta


def generar_respaldo(db: Session, tipo: str, id_usuario: int) -> dict:
    """Escribe backups/respaldo_<tipo>_<fecha>.sql, lo copia a la unidad externa y aplica la retención."""
    if tipo not in TIPOS:
        raise DatosInvalidos(f"Tipo de respaldo no válido: {tipo}.")
    CARPETA_BACKUPS.mkdir(parents=True, exist_ok=True)
    ahora = tiempo.ahora_local()
    nombre = f"respaldo_{tipo}_{ahora.strftime('%Y%m%d_%H%M%S')}.sql"
    ruta = CARPETA_BACKUPS / nombre

    escribir_volcado(ruta, tipo)
    limpiar_antiguos(CARPETA_BACKUPS)

    copia = _copiar_a_externa(ruta)
    ubicacion = "local + externa" if copia["externo"] else "solo local"
    registrar_bitacora(db, id_usuario, "RESPALDO_DB", f"Copia de seguridad generada ({ubicacion}): {nombre}")
    if copia.get("registrar"):
        registrar_bitacora(db, id_usuario, "RESPALDO_EXTERNO", copia["aviso"])
    db.commit()

    mensaje = f"Respaldo generado correctamente: {nombre}"
    if copia["externo"]:
        mensaje += " (copiado también a la unidad externa)"
    return {"mensaje": mensaje, "archivo": nombre, "externo": copia["externo"],
            "aviso_externo": copia["aviso"], "falla_externa": bool(copia.get("registrar"))}


# ---------------------------------------------------------
# Respaldo diario programado
# ---------------------------------------------------------
class _CandadoArchivo:
    """Candado entre procesos: crear el archivo con O_EXCL. Sin dependencias."""

    def __init__(self, ruta: Path):
        self.ruta = ruta
        self.tomado = False

    def __enter__(self):
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                self.tomado = True
                break
            except FileExistsError:
                try:
                    if _time.time() - self.ruta.stat().st_mtime > CANDADO_VENCIDO:
                        self.ruta.unlink(missing_ok=True)   # abandonado (proceso que murió)
                        continue
                except FileNotFoundError:
                    continue
                break
        return self

    def __exit__(self, *exc):
        if self.tomado:
            self.ruta.unlink(missing_ok=True)
        return False


def revisar_respaldo_diario() -> Optional[str]:
    """
    Calcula el último horario programado que ya pasó (hoy a la hora si ya pasó; si
    no, ayer a la hora) y, si no existe un respaldo diario generado desde ese
    momento, lo genera. Así se recupera el diario perdido cuando la laptop estaba
    apagada a la hora programada. Regresa el nombre del archivo generado o None.
    Nunca lanza excepción: los errores van al log y a la bitácora.
    """
    momento = ultimo_programado()
    if diario_desde(momento) is not None:
        return None

    with _candado_hilo, _CandadoArchivo(CARPETA_BACKUPS / ".respaldo_diario.lock") as candado:
        if not candado.tomado:
            logger.info("Otro proceso está generando el respaldo diario; se omite.")
            return None
        if diario_desde(momento) is not None:   # otro proceso lo terminó mientras esperábamos
            return None

        db = SessionLocal()
        admin_id = None
        try:
            admin = primer_admin(db)
            if admin is None:
                logger.warning("Respaldo diario omitido: no existe ningún usuario Administrador.")
                return None
            admin_id = admin.id_usuario
            resultado = generar_respaldo(db, tipo="diario", id_usuario=admin_id)
            logger.info("Respaldo diario: %s", resultado["archivo"])
            return resultado["archivo"]
        except Exception as e:
            logger.exception("No se pudo generar el respaldo diario")
            try:
                db.rollback()
                if admin_id is not None:
                    detalle = e.mensaje if isinstance(e, ErrorNegocio) else str(e)
                    registrar_bitacora(db, admin_id, "RESPALDO_DIARIO_ERROR", f"Falló el respaldo diario: {detalle}")
                    db.commit()
            except Exception:
                logger.exception("Tampoco se pudo registrar la falla del respaldo diario en la bitácora")
            return None
        finally:
            db.close()


def _ciclo():
    while not _detener.is_set():
        try:
            revisar_respaldo_diario()
        except Exception:      # revisar_respaldo_diario ya atrapa todo; esto es por si acaso
            logger.exception("Error inesperado en el programador de respaldos")
        _detener.wait(INTERVALO_REVISION)


def iniciar_programador() -> None:
    """Arranca el hilo daemon (una vez por proceso). La primera revisión es inmediata (recuperación)."""
    global _hilo
    if _hilo is not None and _hilo.is_alive():
        return
    _detener.clear()
    _hilo = threading.Thread(target=_ciclo, name="respaldo-diario", daemon=True)
    _hilo.start()
    logger.info("Respaldo diario programado a las %s (%s).", hora_programada().strftime("%H:%M"), tiempo.NOMBRE_ZONA)


def detener_programador() -> None:
    _detener.set()


# ---------------------------------------------------------
# Respaldo al cerrar (una sola vez por proceso)
# ---------------------------------------------------------
def reiniciar_cierre() -> None:
    """Al arrancar: el proceso aún no ha hecho su respaldo de cierre."""
    global _cierre_hecho
    with _candado_cierre:
        _cierre_hecho = False


def respaldo_al_cerrar(origen: str = "shutdown") -> Optional[str]:
    """
    Genera el respaldo auto_cierre de forma síncrona, una sola vez por proceso: si
    ya lo hizo el manejador de consola de Windows, el shutdown normal no lo repite
    (y viceversa). Regresa el nombre del archivo o None. Nunca lanza excepción.
    """
    global _cierre_hecho
    with _candado_cierre:
        if _cierre_hecho:
            logger.info("Respaldo al cerrar (%s) omitido: ya se respaldó al cerrar.", origen)
            return None
        _cierre_hecho = True      # aunque falle: al cerrar no hay tiempo para reintentar
        db = SessionLocal()
        try:
            admin = primer_admin(db)
            if admin is None:
                logger.warning("Respaldo al cerrar omitido: no existe ningún usuario Administrador.")
                return None
            resultado = generar_respaldo(db, tipo="auto_cierre", id_usuario=admin.id_usuario)
            logger.info("Respaldo al cerrar (%s): %s", origen, resultado["archivo"])
            return resultado["archivo"]
        except Exception:
            logger.exception("No se pudo generar el respaldo automático al cerrar (%s)", origen)
            return None
        finally:
            db.close()


# Windows: cerrar la ventana de la consola (X), cerrar sesión o apagar mata el proceso
# sin pasar por el evento shutdown. SetConsoleCtrlHandler avisa antes (Windows da ~5 s).
CTRL_CLOSE_EVENT = 2
CTRL_LOGOFF_EVENT = 5
CTRL_SHUTDOWN_EVENT = 6
EVENTOS_CIERRE = {CTRL_CLOSE_EVENT: "cerrar ventana", CTRL_LOGOFF_EVENT: "cerrar sesión",
                  CTRL_SHUTDOWN_EVENT: "apagar equipo"}
_manejador_consola = None        # referencia viva al callback de ctypes (si se libera, Windows truena)


def manejar_evento_consola(evento: int) -> bool:
    """
    Manejador de consola: en cierre/cierre de sesión/apagado genera el respaldo
    auto_cierre. Siempre regresa False para que Windows siga con su manejo normal
    (Ctrl+C lo atiende uvicorn y termina con el shutdown de siempre).
    """
    if evento in EVENTOS_CIERRE:
        detener_programador()
        respaldo_al_cerrar(origen=EVENTOS_CIERRE[evento])
    return False


def registrar_manejador_consola() -> bool:
    """Solo en Windows (os.name == 'nt'); en Linux/Codespaces no hace nada. Sin dependencias."""
    global _manejador_consola
    if os.name != "nt" or _manejador_consola is not None:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        tipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
        _manejador_consola = tipo(lambda evento: bool(manejar_evento_consola(int(evento))))
        if not ctypes.windll.kernel32.SetConsoleCtrlHandler(_manejador_consola, True):
            logger.warning("No se pudo registrar el respaldo al cerrar la ventana de la consola.")
            _manejador_consola = None
            return False
        return True
    except Exception:
        logger.exception("No se pudo registrar el manejador de cierre de la consola")
        _manejador_consola = None
        return False



# ---------------------------------------------------------
# Consultas para la pantalla Respaldos
# ---------------------------------------------------------
def listar_respaldos() -> dict:
    limpiar_antiguos(CARPETA_BACKUPS)
    lista = []
    for f in archivos_locales():
        stat = f.stat()
        info = info_nombre(f.name)
        fecha = info["fecha"] if info else datetime.fromtimestamp(stat.st_mtime, tiempo.ZONA_NEGOCIO)
        tipo = info["tipo"] if info else "desconocido"
        externa = esta_en_externa(f.name)
        lista.append({
            "archivo": f.name,
            "folio": folio(f.name),
            "fecha": fecha.strftime("%d/%m/%Y %H:%M"),
            "tipo_clave": tipo,
            "tipo": etiqueta_tipo(tipo),
            "estado": "COMPLETADO",
            "externa": externa,
            "ubicacion": "Local + externa" if externa else "Local",
            "tamano": f"{round(stat.st_size / 1024, 1)} KB",
        })
    return {
        "estado_servidor": "ESTABLE",
        "ultimo_respaldo": lista[0]["fecha"] if lista else "Sin respaldos previos",
        "respaldos": lista,
    }


def estado_respaldos() -> dict:
    ultimo = ultimo_diario()
    info = info_nombre(ultimo.name) if ultimo else None
    ahora = tiempo.ahora_local().replace(tzinfo=None)
    proximo = proximo_respaldo(ahora)
    return {
        "hora_programada": hora_programada().strftime("%H:%M"),
        "zona_horaria": tiempo.NOMBRE_ZONA,
        "proximo_respaldo": proximo.strftime("%d/%m/%Y %H:%M"),
        "proximo_pendiente": diario_pendiente(ahora),
        "ultimo_diario": info["fecha"].strftime("%d/%m/%Y %H:%M") if info else None,
        "ultimo_diario_archivo": ultimo.name if ultimo else None,
        "unidad_externa": estado_externa(),
        "ruta_externa": str(carpeta_externa()) if carpeta_externa() else "",
        "retencion_dias": DIAS_RETENCION,
    }


def guardar_hora(db: Session, hora: str, id_usuario: int) -> dict:
    """Hora del respaldo diario elegida por el Administrador (HH:MM). Se guarda en el archivo local."""
    valor = (hora or "").strip() if isinstance(hora, str) else ""
    if not PATRON_HORA.match(valor):
        raise DatosInvalidos("La hora debe tener el formato HH:MM (de 00:00 a 23:59).")
    anterior = hora_programada().strftime("%H:%M")
    _guardar_config(hora=valor)
    registrar_bitacora(db, id_usuario, "RESPALDO_HORA_CAMBIADA",
                       f"Hora del respaldo diario: {anterior} -> {valor}")
    db.commit()
    return {"mensaje": f"Hora del respaldo diario guardada: {valor}.", **estado_respaldos()}


def guardar_ruta_externa(db: Session, ruta: str, id_usuario: int) -> dict:
    """
    Carpeta de la unidad externa. Se guarda aunque no exista en este momento (la USB puede
    estar desconectada), pero la respuesta trae el aviso de 'no disponible' (RF 15 CA2).
    Vacía = sin unidad externa.
    """
    valor = (ruta or "").strip().strip('"').strip() if isinstance(ruta, str) else ""
    if len(valor) > MAX_RUTA:
        raise DatosInvalidos(f"La ruta de la unidad externa no puede tener más de {MAX_RUTA} caracteres.")
    if any(ord(ch) < 32 for ch in valor):
        raise DatosInvalidos("La ruta de la unidad externa tiene caracteres no válidos.")
    anterior = carpeta_externa()
    _guardar_config(ruta_externa=valor)
    ext = estado_externa()
    registrar_bitacora(db, id_usuario, "RESPALDO_RUTA_EXTERNA",
                       f"Unidad externa: {anterior or 'sin configurar'} -> {valor or 'sin configurar'} ({ext['texto']})"[:255])
    db.commit()
    if ext["estado"] == "no_disponible":
        aviso = f"La carpeta {valor} no está disponible: las copias quedarán solo en local hasta que se conecte la unidad."
        mensaje = "Ruta guardada, pero la unidad externa no está disponible."
    elif ext["estado"] == "no_configurada":
        aviso, mensaje = None, "Se quitó la unidad externa: las copias se guardarán solo en local."
    else:
        aviso, mensaje = None, f"Unidad externa guardada: {valor}."
    return {"mensaje": mensaje, "aviso_externo": aviso, **estado_respaldos()}


def respaldo_manual(db: Session, tipo: str, id_usuario: int) -> dict:
    # Desde la pantalla solo se generan respaldos manuales; diario y al cerrar son automáticos.
    if tipo != "manual":
        raise DatosInvalidos("Desde la pantalla solo se pueden generar respaldos manuales.")
    return generar_respaldo(db, "manual", id_usuario)


def ruta_para_descargar(nombre_archivo: str) -> Path:
    if "/" in nombre_archivo or "\\" in nombre_archivo or not nombre_archivo.endswith(".sql"):
        raise DatosInvalidos("Nombre de archivo no válido.")
    ruta = CARPETA_BACKUPS / nombre_archivo
    if not ruta.exists():
        raise NoEncontrado("Archivo de respaldo no encontrado.")
    return ruta

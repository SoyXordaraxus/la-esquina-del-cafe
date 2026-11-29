"""
Secretos locales del establecimiento: clave para firmar sesiones.

Si SECRET_KEY no está definida en el entorno, el valor se genera al azar
la primera vez (módulo secrets) y se guarda en un archivo local, ignorado por git y con
permisos solo para el dueño (0600), para reutilizarlo en los siguientes arranques:

    backend/.clave_sesion     clave para firmar los tokens (SECRET_KEY)

Nunca se usa un valor fijo escrito en el código. La carpeta se puede cambiar con
ESQUINA_SECRETOS_DIR (las pruebas usan una carpeta temporal).
"""
import logging
import os
import secrets
from pathlib import Path
from typing import Callable, Tuple

logger = logging.getLogger("esquina.secretos")

ARCHIVO_CLAVE = ".clave_sesion"

# Valores publicados en el repositorio (versiones anteriores, .env.ejemplo, README): si alguien
# copia el ejemplo tal cual, se tratan como "no definida" y se usa el valor local aleatorio.
VALORES_PUBLICOS = {
    "esquina-del-cafe-clave-de-desarrollo",
    "cambia-esto-por-un-texto-largo-y-secreto",
}


def _del_entorno(nombre: str) -> str:
    valor = (os.getenv(nombre) or "").strip()
    if valor and valor in VALORES_PUBLICOS:
        logger.warning("%s tiene un valor de ejemplo publicado en el repositorio: se ignora y se usa "
                       "el valor local aleatorio.", nombre)
        return ""
    return valor


def carpeta_secretos() -> Path:
    return Path(os.getenv("ESQUINA_SECRETOS_DIR") or Path(__file__).resolve().parent.parent)


def _leer_o_generar(archivo: str, generar: Callable[[], str]) -> Tuple[str, bool]:
    """Devuelve (valor, recien_creado). Crea el archivo con permisos 0600 sin carrera."""
    ruta = carpeta_secretos() / archivo
    try:
        valor = ruta.read_text(encoding="utf-8").strip()
        if valor:
            return valor, False
    except FileNotFoundError:
        pass
    valor = generar()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(ruta), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # Otro proceso lo creó al mismo tiempo (o estaba vacío): se reescribe solo si sigue vacío
        existente = ruta.read_text(encoding="utf-8").strip()
        if existente:
            return existente, False
        fd = os.open(str(ruta), os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(valor + "\n")
    try:
        os.chmod(str(ruta), 0o600)   # en Windows solo quita/pone "solo lectura"; no falla
    except OSError:
        pass
    return valor, True


def clave_sesion() -> str:
    """SECRET_KEY del entorno o la clave local aleatoria (se genera una sola vez)."""
    del_entorno = _del_entorno("SECRET_KEY")
    if del_entorno:
        return del_entorno
    valor, nuevo = _leer_o_generar(ARCHIVO_CLAVE, lambda: secrets.token_urlsafe(48))
    if nuevo:
        logger.warning("SECRET_KEY no está definida: se generó una clave aleatoria en %s "
                       "(se reutiliza en los siguientes arranques).", carpeta_secretos() / ARCHIVO_CLAVE)
    return valor

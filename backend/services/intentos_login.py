"""
Límite de intentos fallidos de inicio de sesión (fuerza bruta).

Cada cuenta (o texto de usuario, si no corresponde a ninguna) admite MAX_INTENTOS fallidos
dentro de VENTANA_SEGUNDOS; al llegar al límite queda bloqueada hasta que el intento más
antiguo salga de la ventana (como máximo 15 minutos), aunque luego escriba la contraseña
correcta. Un inicio de sesión correcto borra el conteo.

Se guarda en memoria del proceso: al reiniciar el servidor el conteo empieza de cero (es
un sistema de un solo equipo y un solo proceso; ver README, sección Seguridad).
"""
import threading
import time
from collections import deque
from typing import Deque, Dict

MAX_INTENTOS = 5
VENTANA_SEGUNDOS = 15 * 60
MENSAJE_BLOQUEO = "Demasiados intentos, espera unos minutos."

_reloj = time.monotonic          # las pruebas lo reemplazan para simular el paso del tiempo
_fallos: Dict[str, Deque[float]] = {}
_candado = threading.Lock()


def _vigentes(clave: str, ahora: float) -> Deque[float]:
    cola = _fallos.get(clave)
    if cola is None:
        return deque()
    while cola and ahora - cola[0] >= VENTANA_SEGUNDOS:
        cola.popleft()
    if not cola:
        _fallos.pop(clave, None)
    return cola


def esta_bloqueado(clave: str) -> bool:
    with _candado:
        return len(_vigentes(clave, _reloj())) >= MAX_INTENTOS


def registrar_fallo(clave: str) -> int:
    """Anota un intento fallido y devuelve cuántos lleva en la ventana."""
    with _candado:
        ahora = _reloj()
        _vigentes(clave, ahora)
        cola = _fallos.setdefault(clave, deque())
        cola.append(ahora)
        return len(cola)


def limpiar(clave: str) -> None:
    with _candado:
        _fallos.pop(clave, None)


def reiniciar_todo() -> None:
    with _candado:
        _fallos.clear()

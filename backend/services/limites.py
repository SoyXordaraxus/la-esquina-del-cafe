"""
Máximos de negocio para los números que se capturan (bug exploratorio 12).

MySQL (modo estricto) rechaza con error un valor que no cabe en su columna DECIMAL y eso
llegaba al usuario como un 500. Aquí viven, en un solo lugar, los máximos que se validan
ANTES de escribir, con un mensaje legible (400). Cada uno cabe con holgura en su columna y
también en los valores que se calculan con él (totales, conversiones, costos):

  Valor                         Columna            Máximo de negocio
  ----------------------------  -----------------  --------------------------------------
  precio_venta                  DECIMAL(10,2)      $100,000.00
  costo_unitario (por u. compra) DECIMAL(12,4)     $1,000,000.00
  cantidad de un lote (u. base) DECIMAL(10,2)      10,000,000 (después de convertir)
  monto_recibido                DECIMAL(10,2)      $100,000.00
  total de una venta            DECIMAL(10,2)      $1,000,000.00
  cantidad por renglón de venta INT                999
  factor_conversion             DECIMAL(10,4)      de 0.0001 a 100,000
  minimo_reposicion             DECIMAL(10,2)      10,000,000
  cantidad de receta            DECIMAL(10,4)      100,000
  efectivo contado del corte    DECIMAL(10,2)      $10,000,000.00
  costos calculados (merma/PEPS) DECIMAL(10,2)     $99,999,999.99 (tope de la columna)

Los valores no finitos (NaN, Infinity: el JSON de Python los acepta) también se rechazan.
"""
import math
from decimal import Decimal

from services.errores import DatosInvalidos

PRECIO_MAX = 100_000.00
COSTO_UNITARIO_MAX = 1_000_000.00
CANTIDAD_LOTE_MAX = 10_000_000
MONTO_RECIBIDO_MAX = 100_000.00
TOTAL_VENTA_MAX = 1_000_000.00
CANTIDAD_VENTA_MAX = 999
FACTOR_MIN = 0.0001
FACTOR_MAX = 100_000
MINIMO_REPOSICION_MAX = 10_000_000
RECETA_CANTIDAD_MAX = 100_000
EFECTIVO_CORTE_MAX = 10_000_000.00
DINERO_COLUMNA_MAX = Decimal("99999999.99")      # DECIMAL(10,2)


def _formato(valor: float, dinero: bool) -> str:
    if dinero:
        return f"${valor:,.2f}"
    return f"{valor:,.4f}".rstrip("0").rstrip(".") if valor != int(valor) else f"{int(valor):,}"


def validar_numero(valor, nombre: str, maximo: float, *, minimo: float = None, dinero: bool = False) -> float:
    """
    Revisa que `valor` sea un número finito <= maximo (y >= minimo si se indica).
    nombre va con artículo y en mayúscula inicial: "El precio", "La cantidad recibida".
    Devuelve el valor como float; si no cumple -> DatosInvalidos (400) con mensaje legible.
    """
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        raise DatosInvalidos(f"{nombre} debe ser un número.")
    if not math.isfinite(numero):
        raise DatosInvalidos(f"{nombre} no es un número válido.")
    if numero > maximo:
        raise DatosInvalidos(f"{nombre} no puede ser mayor a {_formato(maximo, dinero)}.")
    if minimo is not None and numero < minimo:
        raise DatosInvalidos(f"{nombre} no puede ser menor a {_formato(minimo, dinero)}.")
    return numero


def validar_dinero_calculado(valor, descripcion: str) -> Decimal:
    """Un monto calculado (costo de merma, costo PEPS) que no cabría en DECIMAL(10,2) -> 400."""
    monto = valor if isinstance(valor, Decimal) else Decimal(str(valor))
    if not monto.is_finite() or abs(monto) > DINERO_COLUMNA_MAX:
        raise DatosInvalidos(f"{descripcion} excede el máximo que se puede registrar (${DINERO_COLUMNA_MAX:,.2f}). "
                             "Revisa el costo y el factor de conversión del insumo.")
    return monto

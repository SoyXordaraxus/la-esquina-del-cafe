"""
Inventario: existencia vigente unificada (RF 10) y estado de cada lote (RF 5, RF 6).

Una sola definición de "lote vigente", que usan Semáforo, Caja, Panel y
Caducidades, para que todas las pantallas muestren la misma existencia:

    cantidad_disponible > 0
    y estado distinto de Caducado y Agotado
    y (sin caducidad o caducidad >= hoy, fecha del negocio)
"""
from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from models import LoteInsumo
from services.estados import LOTE_AGOTADO, LOTE_CADUCADO, LOTE_VIGENTE
from services.tiempo import hoy_local


def _dec(valor) -> Decimal:
    return valor if isinstance(valor, Decimal) else Decimal(str(valor))


def codigo_insumo(id_insumo: int) -> str:
    """Código visible del insumo: INS-001."""
    return f"INS-{id_insumo:03d}"


def condiciones_lote_vigente(hoy: date) -> tuple:
    """Condiciones SQL de un lote que puede surtir ventas y cuenta en la existencia."""
    return (
        LoteInsumo.cantidad_disponible > 0,
        or_(LoteInsumo.caducidad.is_(None), LoteInsumo.caducidad >= hoy),
        or_(LoteInsumo.estado.is_(None), LoteInsumo.estado.notin_((LOTE_CADUCADO, LOTE_AGOTADO))),
    )


def estado_lote(lote: LoteInsumo, hoy: date) -> str:
    """Estado que se muestra (mismo criterio que condiciones_lote_vigente)."""
    if _dec(lote.cantidad_disponible) <= 0 or (lote.estado or "") == LOTE_AGOTADO:
        return LOTE_AGOTADO
    if (lote.estado or "") == LOTE_CADUCADO or (lote.caducidad is not None and lote.caducidad < hoy):
        return LOTE_CADUCADO
    return LOTE_VIGENTE


def existencias_vigentes(db: Session, hoy: Optional[date] = None,
                         ids: Optional[Iterable[int]] = None) -> Dict[int, Decimal]:
    """{id_insumo: existencia vigente en unidad base}. Los insumos sin lotes vigentes no aparecen."""
    hoy = hoy or hoy_local()
    consulta = (
        select(LoteInsumo.id_insumo, func.coalesce(func.sum(LoteInsumo.cantidad_disponible), 0))
        .where(*condiciones_lote_vigente(hoy))
        .group_by(LoteInsumo.id_insumo)
    )
    if ids is not None:
        consulta = consulta.where(LoteInsumo.id_insumo.in_(list(ids)))
    return {id_insumo: _dec(cantidad) for id_insumo, cantidad in db.execute(consulta).all()}


def lotes_vigentes(db: Session, id_insumo: int, hoy: Optional[date] = None, bloquear: bool = False) -> List[LoteInsumo]:
    """Lotes vigentes de un insumo en orden PEPS: caducidad más próxima y entrada más antigua primero."""
    hoy = hoy or hoy_local()
    consulta = (
        select(LoteInsumo)
        .where(LoteInsumo.id_insumo == id_insumo, *condiciones_lote_vigente(hoy))
        .order_by(
            LoteInsumo.caducidad.is_(None).asc(),
            LoteInsumo.caducidad.asc(),
            LoteInsumo.fecha_entrada.asc(),
            LoteInsumo.id_lote.asc(),
        )
    )
    if bloquear:
        consulta = consulta.with_for_update()
    return list(db.scalars(consulta).all())


def sincronizar_caducidades(db: Session, hoy: Optional[date] = None) -> int:
    """RF 6: pasa a 'Caducado' los lotes vencidos que aún tienen saldo. Regresa cuántos cambió."""
    hoy = hoy or hoy_local()
    vencidos = db.scalars(
        select(LoteInsumo).where(
            LoteInsumo.cantidad_disponible > 0,
            LoteInsumo.caducidad.is_not(None),
            LoteInsumo.caducidad < hoy,
            or_(LoteInsumo.estado.is_(None), LoteInsumo.estado != LOTE_CADUCADO),
        )
    ).all()
    for lote in vencidos:
        lote.estado = LOTE_CADUCADO
    if vencidos:
        db.commit()
    return len(vencidos)

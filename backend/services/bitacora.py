"""Bitácora (RF 13): registro compartido por los servicios y consulta de solo lectura.

La tabla no admite UPDATE ni DELETE (triggers de migraciones.py): solo se inserta y se consulta.
"""
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from models import Bitacora, Usuario
from services.tiempo import formato_local, rango_utc


def registrar_bitacora(db: Session, id_usuario: int, accion: str, detalle: str) -> None:
    """Agrega el registro a la sesión; se guarda con el commit de la operación."""
    db.add(Bitacora(id_usuario=id_usuario, accion=accion, detalle=(detalle or "")[:255]))


def consultar_bitacora(db: Session, id_usuario: Optional[int] = None, fecha_inicio: Optional[date] = None,
                       fecha_fin: Optional[date] = None, limite: int = 200) -> dict:
    consulta = db.query(Bitacora).order_by(Bitacora.fecha_hora.desc(), Bitacora.id_bitacora.desc())
    if id_usuario:
        consulta = consulta.filter(Bitacora.id_usuario == id_usuario)
    if fecha_inicio:
        consulta = consulta.filter(Bitacora.fecha_hora >= rango_utc(fecha_inicio)[0])
    if fecha_fin:
        consulta = consulta.filter(Bitacora.fecha_hora < rango_utc(fecha_fin)[1])

    salida = []
    for b in consulta.limit(min(max(limite, 1), 500)).all():
        usr = db.query(Usuario).filter(Usuario.id_usuario == b.id_usuario).first()
        salida.append({
            "id_bitacora": b.id_bitacora,
            "fecha": formato_local(b.fecha_hora, "%d %b %Y", "—"),
            "hora": formato_local(b.fecha_hora, "%H:%M:%S", "—"),
            "usuario": usr.nombre_usuario if usr else f"Usuario #{b.id_usuario}",
            "rol": usr.rol if usr else "—",
            "accion": b.accion,
            "detalle": b.detalle,
        })
    return {"registros": salida}

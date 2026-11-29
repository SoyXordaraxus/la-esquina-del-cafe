"""
Bitácora del sistema, solo lectura (RF 13) — capa de API, solo Administrador.

  GET /api/admin/bitacora?id_usuario=&fecha_inicio=&fecha_fin=&limite=
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from services.bitacora import consultar_bitacora as consultar
from services.sesion import requiere_admin

router = APIRouter(prefix="/api/admin", tags=["Bitácora"], dependencies=[Depends(requiere_admin)])


@router.get("/bitacora")
def consultar_bitacora(id_usuario: Optional[int] = None, fecha_inicio: Optional[date] = None,
                       fecha_fin: Optional[date] = None, limite: int = 200, db: Session = Depends(get_db)):
    return consultar(db, id_usuario, fecha_inicio, fecha_fin, limite)

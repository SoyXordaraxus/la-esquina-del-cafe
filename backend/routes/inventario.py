"""
Inventario / Semáforo (RF 10, RF 10.1) — capa de API, solo Administrador.

  GET /api/inventario/semaforo -> existencia vigente de cada insumo contra su mínimo
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from services import panel_service
from services.sesion import requiere_admin

router = APIRouter(prefix="/api/inventario", tags=["Inventario"], dependencies=[Depends(requiere_admin)])


@router.get("/semaforo")
def obtener_inventario_semaforo(db: Session = Depends(get_db)):
    return panel_service.inventario_semaforo(db)

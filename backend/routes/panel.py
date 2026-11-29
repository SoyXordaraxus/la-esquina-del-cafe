"""
Panel principal (02_Panel, RF 6.1, RF 10) — capa de API, solo Administrador.

  GET /api/dashboard/resumen -> métricas del día y alertas con destino y nivel_alerta
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from services import panel_service
from services.sesion import requiere_admin

router = APIRouter(prefix="/api/dashboard", tags=["Panel"], dependencies=[Depends(requiere_admin)])


@router.get("/resumen")
def obtener_resumen_dia(db: Session = Depends(get_db)):
    return panel_service.resumen_dia(db)

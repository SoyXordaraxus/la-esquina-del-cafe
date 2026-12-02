"""
Reportes exportables (RF 12, RNF 7) — capa de API, solo Administrador.

  GET /api/admin/reportes            -> vista previa (ventas | consumo | mermas)
  GET /api/admin/reportes/exportar   -> descarga en PDF o CSV
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from database import get_db
from models import Usuario
from services import reportes_service
from services.sesion import requiere_admin

router = APIRouter(prefix="/api/admin", tags=["Reportes"], dependencies=[Depends(requiere_admin)])


@router.get("/reportes")
def consultar_reporte(tipo: str = "ventas", fecha_inicio: Optional[date] = None, fecha_fin: Optional[date] = None,
                      db: Session = Depends(get_db)):
    return reportes_service.consultar_reporte(db, tipo, fecha_inicio, fecha_fin)


@router.get("/reportes/exportar")
def exportar_reporte(tipo: str = "ventas", formato: str = "csv", fecha_inicio: Optional[date] = None,
                     fecha_fin: Optional[date] = None, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    archivo = reportes_service.exportar_reporte(db, admin, tipo, formato, fecha_inicio, fecha_fin)
    return Response(
        content=archivo["contenido"],
        media_type=archivo["media"],
        headers={"Content-Disposition": f'attachment; filename="{archivo["nombre"]}"'},
    )

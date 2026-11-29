"""
Lotes y caducidades (Recepción, Caducidades y Mermas los consultan) — capa de API.

  GET /api/almacen/lotes                -> lotes en orden PEPS con estado y nivel_alerta
                                           (los costos solo se incluyen para el Administrador, RF 11.2)
  GET /api/almacen/caducidades/resumen  -> número del badge de Caducidades (RF 6.1)
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from models import Usuario
from services import inventario_service
from services.sesion import usuario_actual

router = APIRouter(prefix="/api/almacen", tags=["Caducidades"], dependencies=[Depends(usuario_actual)])


@router.get("/lotes")
def listar_lotes(db: Session = Depends(get_db), actual: Usuario = Depends(usuario_actual)):
    return inventario_service.listar_lotes(db, incluir_costos=inventario_service.es_administrador(actual))


@router.get("/caducidades/resumen")
def resumen_caducidades(db: Session = Depends(get_db)):
    return inventario_service.resumen_caducidades(db)

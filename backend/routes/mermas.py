"""
Mermas (RF 11, RF 11.1, RF 11.2) — capa de API/Controladores.

  GET  /api/almacen/mermas               -> últimas mermas (el costo solo para el Administrador)
  POST /api/almacen/mermas/previsualizar -> {requiere_autorizacion, costo?}: el límite de $100 vive
                                            solo en el backend y el costo solo viaja al Administrador
  POST /api/almacen/mermas               -> registra la merma (con contraseña de Admin si hace falta)
"""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from models import Usuario
from services import inventario_service
from services.sesion import usuario_actual

router = APIRouter(prefix="/api/almacen", tags=["Mermas"], dependencies=[Depends(usuario_actual)])


class PrevisualizarMermaSchema(BaseModel):
    id_lote: int
    cantidad: float


class RegistroMermaSchema(BaseModel):
    id_lote: int
    cantidad: float
    motivo: str
    notas: Optional[str] = None
    id_usuario: Optional[int] = None          # se ignora: el rol se toma de la sesión (RF 11.1)
    password_admin: Optional[str] = None      # requerida si la merma supera $100 (cualquier rol, RF 11.1)


@router.get("/mermas")
def listar_mermas(db: Session = Depends(get_db), actual: Usuario = Depends(usuario_actual)):
    return inventario_service.listar_mermas(db, incluir_costos=inventario_service.es_administrador(actual))


@router.post("/mermas/previsualizar")
def previsualizar_merma(datos: PrevisualizarMermaSchema, db: Session = Depends(get_db), actual: Usuario = Depends(usuario_actual)):
    return inventario_service.previsualizar_merma(db, actual, datos.id_lote, datos.cantidad)


@router.post("/mermas")
def registrar_merma(datos: RegistroMermaSchema, db: Session = Depends(get_db), actual: Usuario = Depends(usuario_actual)):
    return inventario_service.registrar_merma(db, actual, datos.id_lote, datos.cantidad, datos.motivo, datos.notas, datos.password_admin)

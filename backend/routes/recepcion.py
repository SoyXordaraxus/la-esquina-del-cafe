"""
Recepción de mercancía (04_Recepción) — capa de API/Controladores.
Solo valida la entrada, aplica la sesión y llama a services/inventario_service.py.

  GET  /api/almacen/catalogos   -> insumos activos y proveedores para el formulario
  POST /api/almacen/recepcion   -> registra un lote (RF 2, RF 4, RF 4.1, RNF 5)
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from models import Usuario
from services import inventario_service
from services.sesion import usuario_actual

router = APIRouter(prefix="/api/almacen", tags=["Recepción"], dependencies=[Depends(usuario_actual)])


class EntradaLoteSchema(BaseModel):
    id_insumo: int
    codigo_lote: Optional[str] = None        # obligatorio; el servicio lo valida con mensaje de negocio
    id_proveedor: Optional[int] = None
    cantidad_ingresada: float
    unidad_compra: str
    costo_unitario: float
    caducidad: Optional[date] = None
    numero_factura: Optional[str] = None
    id_usuario: Optional[int] = None         # se ignora: el usuario se toma de la sesión


@router.get("/catalogos")
def obtener_catalogos_recepcion(db: Session = Depends(get_db)):
    return inventario_service.catalogos_recepcion(db)


@router.post("/recepcion", status_code=201)
def registrar_entrada_lote(datos: EntradaLoteSchema, db: Session = Depends(get_db), actual: Usuario = Depends(usuario_actual)):
    return inventario_service.registrar_entrada_lote(
        db, id_usuario=actual.id_usuario, id_insumo=datos.id_insumo, codigo_lote=datos.codigo_lote,
        id_proveedor=datos.id_proveedor, cantidad_ingresada=datos.cantidad_ingresada, unidad_compra=datos.unidad_compra,
        costo_unitario=datos.costo_unitario, caducidad=datos.caducidad, numero_factura=datos.numero_factura,
    )

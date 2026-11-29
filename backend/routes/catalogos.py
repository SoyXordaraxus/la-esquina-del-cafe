"""
Catálogos de insumos y productos con recetas (RF 2, RF 3, RF 14, RF 18) — capa de API.
Solo valida la entrada (Pydantic), exige rol Administrador y llama a services/catalogo_service.py.
"""
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import Usuario
from services import catalogo_service as servicio
from services.sesion import requiere_admin

router = APIRouter(
    prefix="/api/catalogos",
    tags=["Catálogos (Insumos y Productos)"],
    dependencies=[Depends(requiere_admin)],
)


class InsumoEntrada(BaseModel):
    nombre: str
    categoria: str
    unidad_medida: str
    unidad_compra: str = "pza"
    factor_conversion: float = Field(gt=0)
    es_perecedero: bool = True
    minimo_reposicion: float = Field(ge=0)
    # El estado ya no se cambia aquí: PATCH /insumos/{id}/estado


class RenglonRecetaEntrada(BaseModel):
    id_insumo: int
    cantidad_necesaria: float = Field(gt=0)


class ProductoEntrada(BaseModel):
    nombre: str
    categoria: str
    precio_venta: float = Field(gt=0)
    receta: List[RenglonRecetaEntrada] = Field(min_length=1)
    # El estado ya no se cambia aquí: PATCH /productos/{id}/estado


class EstadoEntrada(BaseModel):
    estado: str = Field(min_length=1)   # "Activo" | "Inactivo" (sin importar mayúsculas)


# ---------------------------------------------------------------- insumos
@router.get("/insumos")
def listar_insumos(incluir_inactivos: bool = True, db: Session = Depends(get_db)):
    return servicio.listar_insumos(db, incluir_inactivos)


@router.post("/insumos", status_code=201)
def crear_insumo(datos: InsumoEntrada, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return servicio.crear_insumo(datos, db, admin)


@router.put("/insumos/{id_insumo}")
def actualizar_insumo(id_insumo: int, datos: InsumoEntrada, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return servicio.actualizar_insumo(id_insumo, datos, db, admin)


@router.patch("/insumos/{id_insumo}/estado")
def cambiar_estado_insumo(id_insumo: int, datos: EstadoEntrada, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return servicio.cambiar_estado_insumo(id_insumo, datos, db, admin)


@router.delete("/insumos/{id_insumo}")
def eliminar_insumo(id_insumo: int, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return servicio.eliminar_insumo(id_insumo, db, admin)


# ---------------------------------------------------------------- productos y recetas
@router.get("/productos")
def listar_productos_con_recetas(db: Session = Depends(get_db)):
    return servicio.listar_productos_con_recetas(db)


@router.post("/productos", status_code=201)
def crear_producto(datos: ProductoEntrada, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return servicio.crear_producto(datos, db, admin)


@router.put("/productos/{id_producto}")
def actualizar_producto(id_producto: int, datos: ProductoEntrada, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return servicio.actualizar_producto(id_producto, datos, db, admin)


@router.patch("/productos/{id_producto}/estado")
def cambiar_estado_producto(id_producto: int, datos: EstadoEntrada, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return servicio.cambiar_estado_producto(id_producto, datos, db, admin)


@router.delete("/productos/{id_producto}")
def eliminar_producto(id_producto: int, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return servicio.eliminar_producto(id_producto, db, admin)

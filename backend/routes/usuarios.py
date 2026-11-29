"""
Gestión de usuarios (RF 1, RF 1.1, RF 14) — capa de API/Controladores, solo Administrador.

  GET  /api/admin/usuarios        -> lista
  POST /api/admin/usuarios        -> alta (contraseña con la política de RF 1.1)
  PUT  /api/admin/usuarios/{id}   -> edición y Activo/Inactivo (no hay eliminación: RF 1 pide desactivar)
"""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import Usuario
from services import usuario_service
from services.sesion import requiere_admin

router = APIRouter(prefix="/api/admin", tags=["Usuarios"], dependencies=[Depends(requiere_admin)])


class UsuarioCrearSchema(BaseModel):
    nombre_usuario: str
    correo: Optional[str] = None             # opcional (CP-FUN-01); vacío -> NULL
    contrasena: str = Field(min_length=8)    # 422 si es corta (config.js lo traduce); el resto de RF 1.1 en el servicio
    rol: str                                 # "Administrador" | "Cajero"
    id_admin: Optional[int] = None           # se ignora: el administrador se toma de la sesión


class UsuarioEditarSchema(BaseModel):
    nombre_usuario: str
    correo: Optional[str] = None
    contrasena: Optional[str] = None
    rol: str
    estado: str                              # "Activo" | "Inactivo"
    id_admin: Optional[int] = None


@router.get("/usuarios")
def listar_usuarios(db: Session = Depends(get_db)):
    return usuario_service.listar_usuarios(db)


@router.post("/usuarios", status_code=201)
def crear_usuario(datos: UsuarioCrearSchema, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return usuario_service.crear_usuario(db, admin.id_usuario, datos.nombre_usuario, datos.correo, datos.contrasena, datos.rol)


@router.put("/usuarios/{id_usuario}")
def editar_usuario(id_usuario: int, datos: UsuarioEditarSchema, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return usuario_service.editar_usuario(db, admin.id_usuario, id_usuario, datos.nombre_usuario, datos.correo,
                                          datos.contrasena, datos.rol, datos.estado)

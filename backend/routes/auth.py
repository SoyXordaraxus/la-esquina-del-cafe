"""
Inicio de sesión y recuperación de contraseña (RF 1, RF 1.1, RF 1.2) — capa de API.
Rutas públicas (sin token), salvo logout. La lógica está en services/usuario_service.py.

  POST /api/auth/login      -> token y datos de la sesión
  POST /api/auth/recuperar  -> nueva contraseña con el código maestro del establecimiento
  POST /api/auth/logout     -> invalida el token actual (requiere sesión)
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import Usuario
from services import usuario_service
from services.sesion import usuario_actual

router = APIRouter(prefix="/api/auth", tags=["Sesión"])


class LoginSchema(BaseModel):
    usuario: str
    contrasena: str


class RecuperarContrasenaSchema(BaseModel):
    usuario: str = Field(..., min_length=1)
    codigo_maestro: str = Field(..., min_length=1)
    nueva_contrasena: str = Field(..., min_length=1)   # la política se valida en el servicio


@router.post("/login")
def iniciar_sesion(datos: LoginSchema, db: Session = Depends(get_db)):
    return usuario_service.iniciar_sesion(db, datos.usuario, datos.contrasena)


# El 403 por código incorrecto no es "sesión vencida": config.js solo cierra sesión con 401
# y además excluye esta ruta.
@router.post("/recuperar")
def recuperar_contrasena(datos: RecuperarContrasenaSchema, db: Session = Depends(get_db)):
    return usuario_service.recuperar_contrasena(db, datos.usuario, datos.codigo_maestro, datos.nueva_contrasena)


@router.post("/logout")
def cerrar_sesion(usuario: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return usuario_service.cerrar_sesion(db, usuario)

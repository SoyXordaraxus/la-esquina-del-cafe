"""
Respaldos de la base de datos (RF 15) — capa de API, solo Administrador.
La lógica (volcado, programador diario, unidad externa, retención) está en services/respaldos.py.

  GET  /api/admin/respaldos                      -> historial con folio, tipo y ubicación
  GET  /api/admin/respaldos/estado               -> hora programada, próximo, último diario, unidad externa
  POST /api/admin/respaldos/ejecutar             -> respaldo manual
  PUT  /api/admin/respaldos/hora                 -> hora del respaldo diario (HH:MM)
  PUT  /api/admin/respaldos/unidad-externa       -> carpeta de la unidad externa
  GET  /api/admin/respaldos/descargar/{archivo}  -> descarga del .sql
"""
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from models import Usuario
from services import respaldos
from services.sesion import requiere_admin

router = APIRouter(prefix="/api/admin", tags=["Respaldos"], dependencies=[Depends(requiere_admin)])


@router.get("/respaldos")
def listar_respaldos():
    return respaldos.listar_respaldos()


@router.get("/respaldos/estado")
def estado_respaldos():
    return respaldos.estado_respaldos()


@router.post("/respaldos/ejecutar")
def ejecutar_respaldo_sql(tipo: str = "manual", db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return respaldos.respaldo_manual(db, tipo, admin.id_usuario)


class HoraRespaldo(BaseModel):
    hora: str


class RutaExterna(BaseModel):
    ruta: str = ""


@router.put("/respaldos/hora")
def guardar_hora(datos: HoraRespaldo, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return respaldos.guardar_hora(db, datos.hora, admin.id_usuario)


@router.put("/respaldos/unidad-externa")
def guardar_unidad_externa(datos: RutaExterna, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    return respaldos.guardar_ruta_externa(db, datos.ruta, admin.id_usuario)


@router.get("/respaldos/descargar/{nombre_archivo}")
def descargar_respaldo(nombre_archivo: str):
    ruta = respaldos.ruta_para_descargar(nombre_archivo)
    return Response(
        content=ruta.read_bytes(),
        media_type="application/sql",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )

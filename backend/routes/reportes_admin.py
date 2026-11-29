import re
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from services.bitacora import registrar_bitacora
from services.contrasenas import MENSAJE_POLITICA, cumple_politica, hashear
from services.reportes_export import (
    cantidades_por_unidad, dinero, fecha_dmy, generar_csv, generar_pdf, meta_reporte, nombre_archivo, numero,
)
from services.sesion import requiere_admin
from services.venta_service import ESTADOS_ANULADOS, TIPO_DEVOLUCION_A_MERMA, TIPO_ENTRADA_DEVOLUCION, deducciones
from services import respaldos
from services.tiempo import NOMBRE_ZONA, ZONA_NEGOCIO, ahora_local, formato_local, hoy_local, rango_utc
from models import (
    Usuario,
    Insumo,
    LoteInsumo,
    Venta,
    DetalleVenta,
    Producto,
    MovimientoInventario,
    Merma,
    Bitacora,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["Administración, Reportes y Auditoría"],
    dependencies=[Depends(requiere_admin)],
)



# =========================================================
# 3. BITÁCORA DEL SISTEMA - SOLO LECTURA (RF 13)
# =========================================================
@router.get("/bitacora")
def consultar_bitacora(
    id_usuario: Optional[int] = None,
    fecha_inicio: Optional[date] = None,
    fecha_fin: Optional[date] = None,
    limite: int = 200,
    db: Session = Depends(get_db),
):
    consulta = db.query(Bitacora).order_by(Bitacora.fecha_hora.desc(), Bitacora.id_bitacora.desc())

    if id_usuario:
        consulta = consulta.filter(Bitacora.id_usuario == id_usuario)
    if fecha_inicio:
        consulta = consulta.filter(Bitacora.fecha_hora >= rango_utc(fecha_inicio)[0])
    if fecha_fin:
        consulta = consulta.filter(Bitacora.fecha_hora < rango_utc(fecha_fin)[1])

    registros = consulta.limit(min(max(limite, 1), 500)).all()
    salida = []
    for b in registros:
        usr = db.query(Usuario).filter(Usuario.id_usuario == b.id_usuario).first()
        salida.append({
            "id_bitacora": b.id_bitacora,
            "fecha": formato_local(b.fecha_hora, "%d %b %Y", "—"),
            "hora": formato_local(b.fecha_hora, "%H:%M:%S", "—"),
            "usuario": usr.nombre_usuario if usr else f"Usuario #{b.id_usuario}",
            "rol": usr.rol if usr else "—",
            "accion": b.accion,
            "detalle": b.detalle,
        })
    return {"registros": salida}


# =========================================================
# 4. RESPALDOS DE BASE DE DATOS (RF 21) - lógica en services/respaldos.py
# =========================================================
generar_respaldo = respaldos.generar_respaldo   # usado por main.py (respaldo al cerrar)


@router.get("/respaldos")
def listar_respaldos():
    respaldos.limpiar_antiguos(respaldos.CARPETA_BACKUPS)
    lista = []
    for f in respaldos.archivos_locales():
        stat = f.stat()
        info = respaldos.info_nombre(f.name)
        fecha = info["fecha"] if info else datetime.fromtimestamp(stat.st_mtime, ZONA_NEGOCIO)
        tipo = info["tipo"] if info else "desconocido"
        externa = respaldos.esta_en_externa(f.name)
        lista.append({
            "archivo": f.name,
            "folio": respaldos.folio(f.name),
            "fecha": fecha.strftime("%d/%m/%Y %H:%M"),
            "tipo_clave": tipo,
            "tipo": respaldos.etiqueta_tipo(tipo),
            "estado": "COMPLETADO",
            "externa": externa,
            "ubicacion": "Local + externa" if externa else "Local",
            "tamano": f"{round(stat.st_size / 1024, 1)} KB",
        })
    return {
        "estado_servidor": "ESTABLE",
        "ultimo_respaldo": lista[0]["fecha"] if lista else "Sin respaldos previos",
        "respaldos": lista,
    }


@router.get("/respaldos/estado")
def estado_respaldos():
    ultimo = respaldos.ultimo_diario()
    info = respaldos.info_nombre(ultimo.name) if ultimo else None
    ext = respaldos.estado_externa()
    proximo = respaldos.proximo_respaldo()
    return {
        "hora_programada": respaldos.hora_programada().strftime("%H:%M"),
        "zona_horaria": NOMBRE_ZONA,
        "proximo_respaldo": proximo.strftime("%d/%m/%Y %H:%M"),
        "proximo_pendiente": proximo <= ahora_local().replace(tzinfo=None),
        "ultimo_diario": info["fecha"].strftime("%d/%m/%Y %H:%M") if info else None,
        "ultimo_diario_archivo": ultimo.name if ultimo else None,
        "unidad_externa": ext,
        "retencion_dias": respaldos.DIAS_RETENCION,
    }


@router.post("/respaldos/ejecutar")
def ejecutar_respaldo_sql(tipo: str = "manual", db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    # Desde la pantalla solo se generan respaldos manuales; diario y al cerrar son automáticos.
    if tipo != "manual":
        raise HTTPException(status_code=400, detail="Desde la pantalla solo se pueden generar respaldos manuales.")
    return respaldos.generar_respaldo(db, "manual", admin.id_usuario)


@router.get("/respaldos/descargar/{nombre_archivo}")
def descargar_respaldo(nombre_archivo: str):
    if "/" in nombre_archivo or "\\" in nombre_archivo or not nombre_archivo.endswith(".sql"):
        raise HTTPException(status_code=400, detail="Nombre de archivo no válido.")
    ruta = respaldos.CARPETA_BACKUPS / nombre_archivo
    if not ruta.exists():
        raise HTTPException(status_code=404, detail="Archivo de respaldo no encontrado.")
    return Response(
        content=ruta.read_bytes(),
        media_type="application/sql",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )
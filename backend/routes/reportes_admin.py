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



class UsuarioCrearSchema(BaseModel):
    nombre_usuario: str
    correo: Optional[str] = None   # opcional (CP-FUN-01); vacío -> NULL
    contrasena: str = Field(min_length=8)   # 422 si es corta (config.js lo traduce); el resto de RF 1.1 en el endpoint
    rol: str  # "Administrador" | "Cajero"
    id_admin: int = 1


class UsuarioEditarSchema(BaseModel):
    nombre_usuario: str
    correo: Optional[str] = None
    contrasena: Optional[str] = None
    rol: str
    estado: str  # "Activo" | "Inactivo"
    id_admin: int = 1


# =========================================================
# 1. REPORTES EXPORTABLES (RF 12)
# =========================================================
def _costo_base_lote(lote: Optional[LoteInsumo], insumo: Optional[Insumo]) -> float:
    """costo_unitario del lote es por unidad de compra; se divide entre factor_conversion."""
    if lote is None:
        return 0.0
    factor = float(insumo.factor_conversion or 1) if insumo is not None else 1.0
    return float(lote.costo_unitario) / factor if factor > 0 else float(lote.costo_unitario)


def _construir_datos_reporte(tipo: str, fecha_inicio: date, fecha_fin: date, db: Session) -> dict:
    """
    Estructura común para la vista previa (JSON), el PDF y el CSV:
      titulo, columnas, alineacion (L/R), filas (texto ya formateado), total (fila
      TOTAL formateada) y resumen (números sin formato).
    """
    # Días de calendario del negocio -> rango UTC semiabierto [inicio_dt, fin_dt)
    inicio_dt, fin_dt = rango_utc(fecha_inicio, fecha_fin)

    if tipo == "ventas":
        ventas = (
            db.query(Venta)
            .filter(Venta.fecha_emision_ticket >= inicio_dt, Venta.fecha_emision_ticket < fin_dt)
            .order_by(Venta.fecha_emision_ticket.asc())
            .all()
        )
        por_dia = {}
        for v in ventas:
            dia = formato_local(v.fecha_emision_ticket, "%Y-%m-%d")   # clave ordenable
            d = por_dia.setdefault(dia, {"completadas": 0, "brutas": 0.0, "cancelaciones": 0.0})
            d["brutas"] += float(v.total)
            # RF 9: se resta lo cancelado y lo devuelto (netas = total - total_devuelto)
            d["cancelaciones"] += float(deducciones(v))
            if (v.estado or "").lower() not in ESTADOS_ANULADOS:
                d["completadas"] += 1

        filas = []
        tot = {"completadas": 0, "brutas": 0.0, "cancelaciones": 0.0, "netas": 0.0}
        for dia, d in sorted(por_dia.items()):
            netas = d["brutas"] - d["cancelaciones"]
            for k in ("completadas", "brutas", "cancelaciones"):
                tot[k] += d[k]
            tot["netas"] += netas
            filas.append([
                fecha_dmy(date.fromisoformat(dia)),
                str(d["completadas"]),
                dinero(d["brutas"]),
                dinero(d["cancelaciones"], negativo=True),
                dinero(netas),
            ])

        return {
            "titulo": "Reporte de Ventas Netas",
            "columnas": ["Fecha", "Ventas completadas", "Ventas brutas", "Cancelaciones y devoluciones", "Ventas netas"],
            "alineacion": ["L", "R", "R", "R", "R"],
            "filas": filas,
            "total": ["TOTAL", str(tot["completadas"]), dinero(tot["brutas"]),
                      dinero(tot["cancelaciones"], negativo=True), dinero(tot["netas"])],
            "resumen": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in tot.items()},
        }

    elif tipo == "consumo":
        # Solo ventas no canceladas: al cancelar, lo consumido regresa al lote (o pasa
        # a merma si el lote caducó, y entonces aparece en el reporte de mermas).
        movs = (
            db.query(MovimientoInventario)
            .outerjoin(Venta, Venta.id_venta == MovimientoInventario.id_venta)
            .filter(
                MovimientoInventario.tipo_movimiento == "SALIDA_VENTA",
                MovimientoInventario.fecha_movimiento >= inicio_dt,
                MovimientoInventario.fecha_movimiento < fin_dt,
                (Venta.id_venta.is_(None)) | (func.lower(Venta.estado) != "cancelada"),
            )
            .all()
        )
        # RF 9: lo devuelto (a su lote o a merma) de ventas del periodo no canceladas se descuenta
        devueltos = (
            db.query(MovimientoInventario)
            .join(Venta, Venta.id_venta == MovimientoInventario.id_venta)
            .filter(
                MovimientoInventario.tipo_movimiento.in_((TIPO_ENTRADA_DEVOLUCION, TIPO_DEVOLUCION_A_MERMA)),
                Venta.fecha_emision_ticket >= inicio_dt,
                Venta.fecha_emision_ticket < fin_dt,
                func.lower(Venta.estado) != "cancelada",
            )
            .all()
        )
        insumos = {}
        lotes = {}
        acumulado = {}   # id_insumo -> {"cantidad", "costo", "lotes"}
        for m in movs:
            ins = insumos.setdefault(m.id_insumo, db.get(Insumo, m.id_insumo))
            lote = lotes.setdefault(m.id_lote, db.get(LoteInsumo, m.id_lote) if m.id_lote else None)
            a = acumulado.setdefault(m.id_insumo, {"cantidad": 0.0, "costo": 0.0, "lotes": []})
            a["cantidad"] += float(m.cantidad)
            a["costo"] += float(m.cantidad) * _costo_base_lote(lote, ins)
            if lote is not None and lote.codigo_lote not in a["lotes"]:
                a["lotes"].append(lote.codigo_lote)
        for m in devueltos:
            ins = insumos.setdefault(m.id_insumo, db.get(Insumo, m.id_insumo))
            lote = lotes.setdefault(m.id_lote, db.get(LoteInsumo, m.id_lote) if m.id_lote else None)
            a = acumulado.setdefault(m.id_insumo, {"cantidad": 0.0, "costo": 0.0, "lotes": []})
            a["cantidad"] -= float(m.cantidad)
            a["costo"] -= float(m.cantidad) * _costo_base_lote(lote, ins)
        acumulado = {i: a for i, a in acumulado.items() if round(a["cantidad"], 4) != 0}

        filas = []
        por_unidad = {}
        costo_total = 0.0
        for id_ins, a in sorted(acumulado.items(), key=lambda x: x[1]["costo"], reverse=True):
            ins = insumos.get(id_ins)
            unidad = ins.unidad_medida if ins else ""
            por_unidad[unidad] = por_unidad.get(unidad, 0.0) + a["cantidad"]
            costo_total += a["costo"]
            filas.append([
                ins.nombre if ins else f"Insumo #{id_ins}",
                ins.categoria if ins else "-",
                numero(a["cantidad"]),
                unidad,
                dinero(a["costo"]),
                ", ".join(a["lotes"]),
            ])
        return {
            "titulo": "Reporte de Consumo de Insumos",
            "columnas": ["Insumo", "Categoría", "Cantidad consumida", "Unidad", "Costo", "Lotes"],
            "alineacion": ["L", "L", "R", "L", "R", "L"],
            "filas": filas,
            # Cantidades de unidades distintas no se suman: se desglosan por unidad
            "total": ["TOTAL", "", cantidades_por_unidad(por_unidad), "", dinero(costo_total), ""],
            "resumen": {"insumos_distintos": len(filas), "cantidad_por_unidad": {u: round(v, 2) for u, v in por_unidad.items()},
                        "costo_total": round(costo_total, 2)},
        }

    elif tipo == "mermas":
        mermas = (
            db.query(Merma)
            .filter(Merma.fecha >= inicio_dt, Merma.fecha < fin_dt)
            .order_by(Merma.fecha.asc())
            .all()
        )
        filas = []
        por_unidad = {}
        total_perdida = 0.0
        for m in mermas:
            ins = db.get(Insumo, m.id_insumo)
            lote = db.get(LoteInsumo, m.id_lote) if m.id_lote else None
            unidad = ins.unidad_medida if ins else ""
            costo = float(m.costo_perdida)
            total_perdida += costo
            por_unidad[unidad] = por_unidad.get(unidad, 0.0) + float(m.cantidad)
            filas.append([
                formato_local(m.fecha, "%d/%m/%Y %H:%M"),
                ins.nombre if ins else f"Insumo #{m.id_insumo}",
                numero(m.cantidad),
                unidad,
                m.motivo or "",
                dinero(costo),
                lote.codigo_lote if lote else "-",
            ])
        return {
            "titulo": "Reporte de Mermas",
            "columnas": ["Fecha", "Insumo", "Cantidad", "Unidad", "Motivo", "Costo de pérdida", "Lote"],
            "alineacion": ["L", "L", "R", "L", "L", "R", "L"],
            "filas": filas,
            "total": [f"TOTAL ({len(filas)} {'registro' if len(filas) == 1 else 'registros'})", "",
                      cantidades_por_unidad(por_unidad), "", "", dinero(total_perdida), ""],
            "resumen": {"registros": len(filas), "cantidad_por_unidad": {u: round(v, 2) for u, v in por_unidad.items()},
                        "costo_total": round(total_perdida, 2)},
        }

    raise HTTPException(status_code=400, detail="Tipo de reporte no válido (ventas, consumo, mermas).")


def _periodo(fecha_inicio: Optional[date], fecha_fin: Optional[date]):
    f_fin = fecha_fin or hoy_local()
    f_ini = fecha_inicio or (f_fin - timedelta(days=30))
    if f_ini > f_fin:
        raise HTTPException(status_code=400, detail="La fecha de inicio no puede ser posterior a la fecha final.")
    return f_ini, f_fin


@router.get("/reportes")
def consultar_reporte(
    tipo: str = "ventas",
    fecha_inicio: Optional[date] = None,
    fecha_fin: Optional[date] = None,
    db: Session = Depends(get_db),
):
    f_ini, f_fin = _periodo(fecha_inicio, fecha_fin)
    datos = _construir_datos_reporte(tipo, f_ini, f_fin, db)
    datos["periodo"] = f"{fecha_dmy(f_ini)} al {fecha_dmy(f_fin)}"
    return datos


@router.get("/reportes/exportar")
def exportar_reporte(
    tipo: str = "ventas",
    formato: str = "csv",
    fecha_inicio: Optional[date] = None,
    fecha_fin: Optional[date] = None,
    db: Session = Depends(get_db),
    admin: Usuario = Depends(requiere_admin),
):
    formato = (formato or "").lower()
    if formato not in ("csv", "pdf"):
        raise HTTPException(status_code=400, detail="Formato no soportado. Usa csv o pdf.")
    f_ini, f_fin = _periodo(fecha_inicio, fecha_fin)
    datos = _construir_datos_reporte(tipo, f_ini, f_fin, db)
    meta = meta_reporte((f_ini, f_fin), admin.nombre_usuario, ahora_local())

    if formato == "csv":
        contenido, media = generar_csv(datos, meta), "text/csv; charset=utf-8"
    else:
        try:
            contenido, media = generar_pdf(datos, meta), "application/pdf"
        except RuntimeError as error:   # fpdf2 no instalada
            raise HTTPException(status_code=500, detail=str(error))

    registrar_bitacora(
        db, admin.id_usuario, "REPORTE_GENERADO",
        f"{datos['titulo']} · {fecha_dmy(f_ini)} al {fecha_dmy(f_fin)} · {formato.upper()}",
    )
    db.commit()

    return Response(
        content=contenido,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo(tipo, f_ini, f_fin, formato)}"'},
    )


# =========================================================
# 2. GESTIÓN DE USUARIOS (RF 1, RF 1.1, RF 14)
# =========================================================
PATRON_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalizar_correo(correo: Optional[str]) -> Optional[str]:
    """Correo opcional: vacío -> None; si se captura, se valida el formato."""
    valor = (correo or "").strip().lower()
    if not valor:
        return None
    if not PATRON_CORREO.match(valor):
        raise HTTPException(status_code=400, detail="El correo electrónico no es válido. Ejemplo: nombre@dominio.com")
    return valor


def _validar_password_rf11(pwd: str):
    if not cumple_politica(pwd):
        raise HTTPException(status_code=400, detail=MENSAJE_POLITICA)


@router.get("/usuarios")
def listar_usuarios(db: Session = Depends(get_db)):
    usuarios = db.query(Usuario).order_by(Usuario.id_usuario.asc()).all()
    return {
        "usuarios": [
            {
                "id_usuario": u.id_usuario,
                "nombre_usuario": u.nombre_usuario,
                "correo": u.correo,
                "rol": "Administrador" if "admin" in (u.rol or "").lower() else "Cajero",
                "estado": u.estado or "Activo",
                "fecha_registro": formato_local(u.fecha_registro, "%Y-%m-%d", "—"),
            }
            for u in usuarios
        ]
    }


@router.post("/usuarios", status_code=201)
def crear_usuario(datos: UsuarioCrearSchema, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    datos.id_admin = admin.id_usuario
    nombre = datos.nombre_usuario.strip()
    if not nombre:
        raise HTTPException(status_code=400, detail="El nombre de usuario es obligatorio.")

    correo = _normalizar_correo(datos.correo)
    _validar_password_rf11(datos.contrasena)

    if db.query(Usuario).filter(func.lower(Usuario.nombre_usuario) == nombre.lower()).first():
        raise HTTPException(status_code=409, detail=f"El nombre de usuario «{nombre}» ya está en uso. Elige otro.")
    if correo and db.query(Usuario).filter(func.lower(Usuario.correo) == correo).first():
        raise HTTPException(status_code=409, detail=f"El correo {correo} ya está registrado en otra cuenta.")

    rol_valido = "Administrador" if datos.rol == "Administrador" else "Cajero"
    nuevo = Usuario(
        nombre_usuario=nombre,
        correo=correo,
        contrasena=hashear(datos.contrasena),
        rol=rol_valido,
        estado="Activo",
    )
    db.add(nuevo)
    db.flush()

    db.add(Bitacora(
        id_usuario=datos.id_admin,
        accion="USUARIO_CREADO",
        detalle=f"Cuenta creada: {nuevo.nombre_usuario} ({rol_valido})",
    ))
    db.commit()
    return {"mensaje": "Usuario creado correctamente.", "id_usuario": nuevo.id_usuario}


@router.put("/usuarios/{id_usuario}")
def editar_usuario(id_usuario: int, datos: UsuarioEditarSchema, db: Session = Depends(get_db), admin: Usuario = Depends(requiere_admin)):
    datos.id_admin = admin.id_usuario
    usr = db.query(Usuario).filter(Usuario.id_usuario == id_usuario).first()
    if not usr:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    nombre = datos.nombre_usuario.strip()
    if not nombre:
        raise HTTPException(status_code=400, detail="El nombre de usuario es obligatorio.")
    correo = _normalizar_correo(datos.correo)

    dup_user = (
        db.query(Usuario)
        .filter(func.lower(Usuario.nombre_usuario) == nombre.lower(), Usuario.id_usuario != id_usuario)
        .first()
    )
    if dup_user:
        raise HTTPException(status_code=409, detail=f"El nombre de usuario «{nombre}» ya está en uso. Elige otro.")

    dup_mail = correo and (
        db.query(Usuario)
        .filter(func.lower(Usuario.correo) == correo, Usuario.id_usuario != id_usuario)
        .first()
    )
    if dup_mail:
        raise HTTPException(status_code=409, detail=f"El correo {correo} ya está registrado en otra cuenta.")

    if datos.contrasena:   # vacía = conservar la actual; con espacios no cumple la política
        _validar_password_rf11(datos.contrasena)
        usr.contrasena = hashear(datos.contrasena)

    estado_anterior = usr.estado
    usr.nombre_usuario = nombre
    usr.correo = correo
    usr.rol = "Administrador" if datos.rol == "Administrador" else "Cajero"
    usr.estado = "Activo" if datos.estado == "Activo" else "Inactivo"

    accion = "USUARIO_DESACTIVADO" if (estado_anterior == "Activo" and usr.estado == "Inactivo") else "USUARIO_EDITADO"
    db.add(Bitacora(
        id_usuario=datos.id_admin,
        accion=accion,
        detalle=f"Usuario #{id_usuario} ({usr.nombre_usuario}) · Rol: {usr.rol} · Estado: {usr.estado}",
    ))
    db.commit()
    return {"mensaje": "Datos del usuario actualizados."}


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
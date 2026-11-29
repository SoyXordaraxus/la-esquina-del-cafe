"""
Servicio de reportes (RF 12, RF 20) — capa de Servicios, Diseño v2.1 Fig. 1.

construir_datos_reporte() arma la estructura común de la vista previa, el PDF y el CSV
(services/reportes_export.py los genera): ventas netas (con cancelaciones y devoluciones,
RF 9), consumo de insumos (neto de lo devuelto) y mermas, por días de calendario del negocio.
exportar_reporte() genera el archivo y lo registra en la bitácora en la misma transacción.
"""
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Insumo, LoteInsumo, Merma, MovimientoInventario, Usuario, Venta
from services.bitacora import registrar_bitacora
from services.errores import DatosInvalidos, ErrorInterno
from services.reportes_export import (
    cantidades_por_unidad, dinero, fecha_dmy, generar_csv, generar_pdf, meta_reporte, nombre_archivo, numero,
)
from services.tiempo import ahora_local, formato_local, hoy_local, rango_utc
from services.venta_service import ESTADOS_ANULADOS, TIPO_DEVOLUCION_A_MERMA, TIPO_ENTRADA_DEVOLUCION, deducciones


def _costo_base_lote(lote: Optional[LoteInsumo], insumo: Optional[Insumo]) -> float:
    """costo_unitario del lote es por unidad de compra; se divide entre factor_conversion."""
    if lote is None:
        return 0.0
    factor = float(insumo.factor_conversion or 1) if insumo is not None else 1.0
    return float(lote.costo_unitario) / factor if factor > 0 else float(lote.costo_unitario)


def construir_datos_reporte(tipo: str, fecha_inicio: date, fecha_fin: date, db: Session) -> dict:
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

    raise DatosInvalidos("Tipo de reporte no válido (ventas, consumo, mermas).")


def periodo(fecha_inicio: Optional[date], fecha_fin: Optional[date]):
    f_fin = fecha_fin or hoy_local()
    f_ini = fecha_inicio or (f_fin - timedelta(days=30))
    if f_ini > f_fin:
        raise DatosInvalidos("La fecha de inicio no puede ser posterior a la fecha final.")
    return f_ini, f_fin


def consultar_reporte(db: Session, tipo: str, fecha_inicio: Optional[date], fecha_fin: Optional[date]) -> dict:
    f_ini, f_fin = periodo(fecha_inicio, fecha_fin)
    datos = construir_datos_reporte(tipo, f_ini, f_fin, db)
    datos["periodo"] = f"{fecha_dmy(f_ini)} al {fecha_dmy(f_fin)}"
    return datos


def exportar_reporte(db: Session, usuario: Usuario, tipo: str, formato: str,
                     fecha_inicio: Optional[date], fecha_fin: Optional[date]) -> dict:
    """{"contenido": bytes, "media": tipo MIME, "nombre": archivo}. Registra REPORTE_GENERADO en la bitácora."""
    formato = (formato or "").lower()
    if formato not in ("csv", "pdf"):
        raise DatosInvalidos("Formato no soportado. Usa csv o pdf.")
    f_ini, f_fin = periodo(fecha_inicio, fecha_fin)
    datos = construir_datos_reporte(tipo, f_ini, f_fin, db)
    meta = meta_reporte((f_ini, f_fin), usuario.nombre_usuario, ahora_local())

    if formato == "csv":
        contenido, media = generar_csv(datos, meta), "text/csv; charset=utf-8"
    else:
        try:
            contenido, media = generar_pdf(datos, meta), "application/pdf"
        except RuntimeError as error:   # fpdf2 no instalada
            raise ErrorInterno(str(error))

    registrar_bitacora(db, usuario.id_usuario, "REPORTE_GENERADO",
                       f"{datos['titulo']} · {fecha_dmy(f_ini)} al {fecha_dmy(f_fin)} · {formato.upper()}")
    db.commit()
    return {"contenido": contenido, "media": media, "nombre": nombre_archivo(tipo, f_ini, f_fin, formato)}

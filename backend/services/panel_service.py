"""
Servicio del Panel principal y del Semáforo de inventario (capa de Servicios, Diseño v2.1 Fig. 1).

  - resumen_dia(): ventas y tickets del día (netos de devoluciones, RF 9), mermas del mes y
    alertas de existencias (RF 10) y de caducidad (RF 6.1) con su destino y nivel_alerta.
  - inventario_semaforo(): existencia vigente contra el mínimo (RF 10, RF 10.1).
Solo lectura: no escribe en la base.
"""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Insumo, LoteInsumo, Merma, Venta
from services.estados import LOTE_CADUCADO
from services.inventario_service import (
    DIAS_ALERTA_PREVENTIVA, DIAS_ALERTA_URGENTE, NIVEL_CADUCADO, NIVEL_PREVENTIVO, NIVEL_URGENTE,
    codigo_insumo, estado_lote, existencias_vigentes, lotes_vigentes,
)
from services.tiempo import hoy_local, rango_utc
from services.venta_service import total_neto


# ==========================================
# 1. PANEL PRINCIPAL (02_Panel)
# Cada alerta trae id_insumo, id_lote y "destino" (pantalla a la que lleva el
# botón de Acciones): Reabastecer -> recepcion.html?insumo=, Registrar merma ->
# mermas.html?lote=, Ver lote -> caducidades.html?lote=. Solo Administrador.
# ==========================================
def resumen_dia(db: Session) -> dict:
    hoy = hoy_local()
    limite_caducidad = hoy + timedelta(days=DIAS_ALERTA_PREVENTIVA)  # RF 6.1: alertas hasta 5 días

    # Día y mes de calendario del negocio, convertidos a UTC para comparar
    inicio_dia, fin_dia = rango_utc(hoy)
    ventas_hoy = db.query(Venta).filter(
        Venta.fecha_emision_ticket >= inicio_dia,
        Venta.fecha_emision_ticket < fin_dia,
        func.lower(Venta.estado).in_(("completada", "devolucion_parcial"))
    ).all()

    ventas_dia = sum(float(total_neto(v)) for v in ventas_hoy)   # RF 9: netas de devoluciones
    tickets_dia = len(ventas_hoy)

    inicio_mes, fin_mes = rango_utc(hoy.replace(day=1), hoy)
    mermas = db.query(Merma).filter(Merma.fecha >= inicio_mes, Merma.fecha < fin_mes).all()
    registros_mermas = len(mermas)
    mermas_mes = sum(float(m.costo_perdida) for m in mermas)

    insumos = db.query(Insumo).filter(Insumo.estado == "Activo").all()
    insumos_bajo_minimo = 0
    alertas = []
    existencias = existencias_vigentes(db, hoy)   # RF 10: misma cifra que Semáforo y Caja

    for ins in insumos:
        stock_total = float(existencias.get(ins.id_insumo, 0))
        minimo = float(ins.minimo_reposicion)

        if stock_total <= minimo:
            insumos_bajo_minimo += 1
            primero = next(iter(lotes_vigentes(db, ins.id_insumo, hoy)), None)
            alertas.append({
                "id_insumo": ins.id_insumo,
                "id_lote": primero.id_lote if primero else None,
                "destino": f"recepcion.html?insumo={ins.id_insumo}",
                "insumo": ins.nombre,
                "lote": codigo_insumo(ins.id_insumo),
                "vencimiento": f"Mínimo: {minimo:g} {ins.unidad_medida}",
                "vencimiento_tipo": "neutro",
                "cantidad_restante": f"{stock_total:g} {ins.unidad_medida}",
                "estado": "Stock bajo",
                "estado_tipo": "rojo",
                "nivel_alerta": "stock_bajo",
                "accion": "Reabastecer"
            })

    lotes_proximos = (
        db.query(LoteInsumo)
        .filter(
            LoteInsumo.cantidad_disponible > 0,
            # por vencer (<= 5 días), vencidos, o marcados Caducado aunque su fecha no llegue
            ((LoteInsumo.caducidad != None) & (LoteInsumo.caducidad <= limite_caducidad))
            | (LoteInsumo.estado == LOTE_CADUCADO)
        )
        .order_by(LoteInsumo.caducidad.asc())
        .all()
    )

    # Tarjeta "Próximos a caducar": igual que Caducidades (por_vencer = urgente + preventivo):
    # solo los que vencen en 5 días o menos y NO están caducados. Los caducados se cuentan
    # aparte y siguen apareciendo en la tabla de alertas.
    lotes_proximos_caducar = 0
    lotes_caducados = 0

    for lote in lotes_proximos:
        ins = db.query(Insumo).filter(Insumo.id_insumo == lote.id_insumo).first()
        if not ins:
            continue
        dias = (lote.caducidad - hoy).days if lote.caducidad is not None else None
        codigo_lote = lote.codigo_lote

        if estado_lote(lote, hoy) == LOTE_CADUCADO:
            lotes_caducados += 1
            if dias is not None and dias < 0:
                texto_venc = "Venció ayer" if dias == -1 else f"Venció hace {abs(dias)} días"
            else:
                texto_venc = "Bloqueado (Caducado)"
            alertas.insert(0, {
                "id_insumo": ins.id_insumo,
                "id_lote": lote.id_lote,
                "destino": f"mermas.html?lote={lote.id_lote}",
                "insumo": ins.nombre,
                "lote": codigo_lote,
                "vencimiento": texto_venc,
                "vencimiento_tipo": "rojo",
                "cantidad_restante": f"{float(lote.cantidad_disponible):g} {ins.unidad_medida}",
                "estado": "Caducado",
                "estado_tipo": "rojo",
                "nivel_alerta": NIVEL_CADUCADO,
                "accion": "Registrar merma"
            })
        elif dias <= DIAS_ALERTA_URGENTE:
            lotes_proximos_caducar += 1
            texto_venc = "Vence hoy" if dias == 0 else ("Vence mañana" if dias == 1 else f"Vence en {dias} días")
            alertas.append({
                "id_insumo": ins.id_insumo,
                "id_lote": lote.id_lote,
                "destino": f"caducidades.html?lote={lote.id_lote}",
                "insumo": ins.nombre,
                "lote": codigo_lote,
                "vencimiento": texto_venc,
                "vencimiento_tipo": "rojo",
                "cantidad_restante": f"{float(lote.cantidad_disponible):g} {ins.unidad_medida}",
                "estado": "Urgente",
                "estado_tipo": "rojo",
                "nivel_alerta": NIVEL_URGENTE,
                "accion": "Ver lote"
            })
        else:
            lotes_proximos_caducar += 1
            alertas.append({
                "id_insumo": ins.id_insumo,
                "id_lote": lote.id_lote,
                "destino": f"caducidades.html?lote={lote.id_lote}",
                "insumo": ins.nombre,
                "lote": codigo_lote,
                "vencimiento": f"Vence en {dias} días",
                "vencimiento_tipo": "amarillo",
                "cantidad_restante": f"{float(lote.cantidad_disponible):g} {ins.unidad_medida}",
                "estado": "Por vencer",
                "estado_tipo": "amarillo",
                "nivel_alerta": NIVEL_PREVENTIVO,
                "accion": "Ver lote"
            })

    return {
        "estado_turno": "Regla PEPS activa",
        "metricas": {
            "ventas_dia": round(ventas_dia, 2),
            "tickets_dia": tickets_dia,
            "insumos_bajo_minimo": insumos_bajo_minimo,
            "lotes_proximos_caducar": lotes_proximos_caducar,
            "lotes_caducados": lotes_caducados,       # aparte: no entran en "Próximos a caducar"
            "mermas_mes": round(mermas_mes, 2),
            "registros_mermas": registros_mermas
        },
        "alertas": alertas
    }


# ==========================================
# 2. SEMÁFORO DE INVENTARIO (RF 10, RF 10.1)
# ==========================================
def calcular_estado_semaforo(existencia_actual: float, existencia_minima: float) -> dict:
    """
    RI 3 / RF 10.1: verde > 120 % del mínimo, amarillo > 100 % y hasta 120 %, rojo <= 100 %.
    Con mínimo 0: verde si hay existencias, rojo si no (0 <= 0), porcentaje None ("Sin mínimo").
    Se clasifica con el porcentaje SIN redondear (antes 100.4 % se redondeaba a 100 y salía
    rojo, y 120.4 % salía amarillo); el redondeo es solo para mostrarlo. Decimal evita que el
    error de punto flotante deje un 120 % exacto del lado equivocado.
    """
    if existencia_minima <= 0:
        # RF 2 CA2: el umbral mínimo puede ser 0. RF 10: requiere reabastecimiento si existencias
        # <= mínimo -> con mínimo 0 solo cuando no hay existencias (igual que el Panel). No hay
        # porcentaje que mostrar (sería una división entre 0): se muestra "Sin mínimo".
        base = {"porcentaje": None, "sin_minimo": True}
        if existencia_actual > 0:
            return {"color": "verde", "etiqueta": "Existencias suficientes", **base}
        return {"color": "rojo", "etiqueta": "Existencias críticas", **base}
    exacto = Decimal(str(existencia_actual)) * 100 / Decimal(str(existencia_minima))
    porcentaje = int(exacto.quantize(Decimal(1), rounding=ROUND_HALF_UP))   # solo para mostrar
    if exacto > 120:
        return {"color": "verde", "etiqueta": "Existencias suficientes", "porcentaje": porcentaje}
    elif exacto > 100:
        return {"color": "amarillo", "etiqueta": "Existencias bajas", "porcentaje": porcentaje}
    else:
        return {"color": "rojo", "etiqueta": "Existencias críticas", "porcentaje": porcentaje}


def inventario_semaforo(db: Session) -> dict:
    hoy = hoy_local()
    insumos = db.query(Insumo).filter(Insumo.estado == "Activo").all()

    resultado = []
    resumen = {"verde": 0, "amarillo": 0, "rojo": 0}

    existencias = existencias_vigentes(db, hoy)   # RF 10: excluye Caducado y Agotado (misma función que Caja)
    for ins in insumos:
        existencia_actual = float(existencias.get(ins.id_insumo, 0))
        existencia_minima = float(ins.minimo_reposicion)
        codigo = codigo_insumo(ins.id_insumo)

        estado = calcular_estado_semaforo(existencia_actual, existencia_minima)
        resumen[estado["color"]] += 1

        resultado.append({
            "id": ins.id_insumo,
            "codigo": codigo,
            "nombre": ins.nombre,
            "categoria": ins.categoria,
            "subcategoria": "Perecederos" if ins.es_perecedero else "No perecederos",
            "unidad": ins.unidad_medida,
            "existencia_actual": round(existencia_actual, 2),
            "existencia_minima": round(existencia_minima, 2),
            "semaforo": estado
        })

    return {"resumen": resumen, "total": len(resultado), "productos": resultado}
"""
Servicio de inventario (capa de Servicios, Diseño v2.1 Fig. 1).

  - Existencia vigente unificada (RF 10) y estado de cada lote (RF 5, RF 6).
  - Recepción de lotes con conversión a unidad base (RF 2, RF 4, RF 18).
  - Lista de lotes y alertas de caducidad con nivel_alerta (RF 6, RF 6.1).
  - Mermas: previsualización, autorización > $100 y registro (RF 11, RF 11.1, RF 11.2).
Cada operación que escribe va en una transacción con su bitácora.

Una sola definición de "lote vigente", que usan Semáforo, Caja, Panel y
Caducidades, para que todas las pantallas muestren la misma existencia:

    cantidad_disponible > 0
    y estado distinto de Caducado y Agotado
    y (sin caducidad o caducidad >= hoy, fecha del negocio)
"""
import re
from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from models import Insumo, LoteInsumo, Merma, MovimientoInventario, Proveedor, Usuario
from services.bitacora import registrar_bitacora
from services.contrasenas import verificar
from services import intentos_login
from services.errores import Conflicto, DatosInvalidos, DemasiadosIntentos, NoAutorizado, NoEncontrado
from services.estados import LOTE_AGOTADO, LOTE_CADUCADO, LOTE_VIGENTE
from services.limites import CANTIDAD_LOTE_MAX, COSTO_UNITARIO_MAX, validar_dinero_calculado, validar_numero
from services.tiempo import formato_local, hoy_local


def _dec(valor) -> Decimal:
    return valor if isinstance(valor, Decimal) else Decimal(str(valor))


def codigo_insumo(id_insumo: int) -> str:
    """Código visible del insumo: INS-001."""
    return f"INS-{id_insumo:03d}"


def condiciones_lote_vigente(hoy: date) -> tuple:
    """Condiciones SQL de un lote que puede surtir ventas y cuenta en la existencia."""
    return (
        LoteInsumo.cantidad_disponible > 0,
        or_(LoteInsumo.caducidad.is_(None), LoteInsumo.caducidad >= hoy),
        or_(LoteInsumo.estado.is_(None), LoteInsumo.estado.notin_((LOTE_CADUCADO, LOTE_AGOTADO))),
    )


def estado_lote(lote: LoteInsumo, hoy: date) -> str:
    """Estado que se muestra (mismo criterio que condiciones_lote_vigente)."""
    if _dec(lote.cantidad_disponible) <= 0 or (lote.estado or "") == LOTE_AGOTADO:
        return LOTE_AGOTADO
    if (lote.estado or "") == LOTE_CADUCADO or (lote.caducidad is not None and lote.caducidad < hoy):
        return LOTE_CADUCADO
    return LOTE_VIGENTE


def existencias_vigentes(db: Session, hoy: Optional[date] = None,
                         ids: Optional[Iterable[int]] = None) -> Dict[int, Decimal]:
    """{id_insumo: existencia vigente en unidad base}. Los insumos sin lotes vigentes no aparecen."""
    hoy = hoy or hoy_local()
    consulta = (
        select(LoteInsumo.id_insumo, func.coalesce(func.sum(LoteInsumo.cantidad_disponible), 0))
        .where(*condiciones_lote_vigente(hoy))
        .group_by(LoteInsumo.id_insumo)
    )
    if ids is not None:
        consulta = consulta.where(LoteInsumo.id_insumo.in_(list(ids)))
    return {id_insumo: _dec(cantidad) for id_insumo, cantidad in db.execute(consulta).all()}


def lotes_vigentes(db: Session, id_insumo: int, hoy: Optional[date] = None, bloquear: bool = False) -> List[LoteInsumo]:
    """Lotes vigentes de un insumo en orden PEPS: caducidad más próxima y entrada más antigua primero."""
    hoy = hoy or hoy_local()
    consulta = (
        select(LoteInsumo)
        .where(LoteInsumo.id_insumo == id_insumo, *condiciones_lote_vigente(hoy))
        .order_by(
            LoteInsumo.caducidad.is_(None).asc(),
            LoteInsumo.caducidad.asc(),
            LoteInsumo.fecha_entrada.asc(),
            LoteInsumo.id_lote.asc(),
        )
    )
    if bloquear:
        consulta = consulta.with_for_update()
    return list(db.scalars(consulta).all())


def sincronizar_caducidades(db: Session, hoy: Optional[date] = None) -> int:
    """RF 6: pasa a 'Caducado' los lotes vencidos que aún tienen saldo. Regresa cuántos cambió."""
    hoy = hoy or hoy_local()
    vencidos = db.scalars(
        select(LoteInsumo).where(
            LoteInsumo.cantidad_disponible > 0,
            LoteInsumo.caducidad.is_not(None),
            LoteInsumo.caducidad < hoy,
            or_(LoteInsumo.estado.is_(None), LoteInsumo.estado != LOTE_CADUCADO),
        )
    ).all()
    for lote in vencidos:
        lote.estado = LOTE_CADUCADO
    if vencidos:
        db.commit()
    return len(vencidos)


# =====================================================================
# Recepción de mercancía (RF 2, RF 4, RF 4.1, RF 18)
# =====================================================================
# Nota de recepción (opcional): RF 4 no la pide; se conserva en lote_insumo.numero_factura
# porque el Diseño v2.1 define ese campo. Texto libre corto, sin repetirse para el mismo insumo.
LARGO_MAX_NOTA = 30
# RF 4: código de lote del proveedor: letras, números y guiones, de 3 a 30 caracteres.
PATRON_LOTE = re.compile(r"^[A-Z0-9-]{3,30}$")

# RF 6.1: alertas de caducidad
DIAS_ALERTA_URGENTE = 3       # urgente: vence en 3 días o menos
DIAS_ALERTA_PREVENTIVA = 5    # preventivo: vence en 4 o 5 días
NIVEL_CADUCADO, NIVEL_URGENTE, NIVEL_PREVENTIVO, NIVEL_NINGUNO = "caducado", "urgente", "preventivo", "ninguno"

# RF 11, RF 11.1: motivos de merma y límite que exige contraseña de Administrador (a cualquier rol)
MOTIVOS_MERMA = ("Caducidad", "Derrame", "Error de preparación", "Daño en empaque")
LIMITE_MERMA_SIN_AUTORIZACION = 100.00   # MXN


def normalizar_nota(texto: Optional[str]) -> Optional[str]:
    """Nota de recepción opcional: None si viene vacía; espacios internos colapsados; máx. 30 caracteres."""
    valor = " ".join((texto or "").split())
    if not valor:
        return None
    if len(valor) > LARGO_MAX_NOTA:
        raise DatosInvalidos(f"La nota de recepción admite como máximo {LARGO_MAX_NOTA} caracteres.")
    if any(not ch.isprintable() for ch in valor):
        raise DatosInvalidos("La nota de recepción solo admite texto (sin caracteres de control).")
    return valor


def normalizar_lote(texto: Optional[str]) -> str:
    valor = (texto or "").strip().upper()
    if not valor:
        raise DatosInvalidos("El lote es obligatorio (ej. LA-011126).")
    if not PATRON_LOTE.fullmatch(valor):
        raise DatosInvalidos("El lote debe tener de 3 a 30 caracteres y usar solo letras, números y guiones (ej. LA-011126).")
    return valor


# Múltiplos fijos de las unidades base de masa y volumen (1 kg = 1000 g, 1 L = 1000 ml)
_MULTIPLOS = {"g": ("kg", 1000.0), "ml": ("L", 1000.0), "kg": ("g", 0.001), "l": ("ml", 0.001)}


def _clave_unidad(unidad: Optional[str]) -> str:
    return (unidad or "").strip().lower()


def unidades_validas(insumo: Insumo) -> List[dict]:
    """
    Unidades en que se puede recibir un insumo, con su factor a la unidad base (RF 2, RF 4):
      - su unidad de compra del catálogo (cja, paq, kg, L...) con factor_conversion,
      - el múltiplo de la unidad base (g <-> kg, ml <-> L),
      - la unidad base.
    Es la única fuente: la usan convertir_a_unidad_base() y el selector de recepcion.js.
    """
    base = (insumo.unidad_medida or "").strip()
    unidades: List[dict] = []

    def agregar(unidad: str, factor: float) -> None:
        if unidad and factor > 0 and _clave_unidad(unidad) not in {_clave_unidad(u["unidad"]) for u in unidades}:
            unidades.append({"unidad": unidad, "factor": factor})

    compra = (insumo.unidad_compra or "").strip()
    multiplo = _MULTIPLOS.get(_clave_unidad(base))
    if compra and _clave_unidad(compra) != _clave_unidad(base):
        # Si la unidad de compra es el múltiplo físico (kg, L) manda la equivalencia física
        if multiplo and _clave_unidad(compra) == _clave_unidad(multiplo[0]):
            agregar(multiplo[0], multiplo[1])
        else:
            agregar(compra, float(insumo.factor_conversion or 0))
    if multiplo:
        agregar(multiplo[0], multiplo[1])
    agregar(base, 1.0)
    return unidades


def convertir_a_unidad_base(cantidad: float, unidad_compra: str, insumo: Insumo) -> float:
    """
    RF 2 / RF 4: cantidad recibida -> unidad base. Solo acepta las unidades de
    unidades_validas(); cualquier otra (p. ej. kg para la leche, que va en ml) se rechaza
    con 400 en vez de guardar la cantidad sin convertir.
    """
    clave = _clave_unidad(unidad_compra)
    validas = unidades_validas(insumo)
    for u in validas:
        if _clave_unidad(u["unidad"]) == clave:
            return cantidad * u["factor"]
    lista = ", ".join(u["unidad"] for u in validas)
    raise DatosInvalidos(
        f"La unidad «{(unidad_compra or '').strip() or '(vacía)'}» no es válida para «{insumo.nombre}». "
        f"Usa una de estas: {lista}."
    )


def costo_base_decimal(lote: Optional[LoteInsumo], insumo: Optional[Insumo]) -> Decimal:
    """
    Convención ÚNICA del costo (RF 2, RF 4): lote.costo_unitario es el precio por UNIDAD DE
    COMPRA del catálogo del insumo (lo que dice la factura: $22 por L, $90 por cja), y el
    costo por unidad base es costo_unitario / factor_conversion ($22/L -> $0.022 por ml).
    La usan Recepción, PEPS (costo_aplicado de las ventas), mermas, devoluciones y reportes.
    """
    if lote is None:
        return Decimal("0")
    costo = _dec(lote.costo_unitario)
    factor = _dec(insumo.factor_conversion or 1) if insumo is not None else Decimal("1")
    return costo / factor if factor > 0 else costo


def costo_por_unidad_base(lote: Optional[LoteInsumo], insumo: Optional[Insumo]) -> float:
    """costo_base_decimal() como float (pantallas y reportes)."""
    return float(costo_base_decimal(lote, insumo))


def catalogos_recepcion(db: Session) -> dict:
    insumos = db.query(Insumo).filter(Insumo.estado == "Activo").all()
    proveedores = db.query(Proveedor).all()
    return {
        "insumos": [
            {
                "id_insumo": i.id_insumo,
                "nombre": i.nombre,
                "categoria": i.categoria,
                "unidad_medida": i.unidad_medida,
                "unidad_compra": i.unidad_compra,
                "factor_conversion": float(i.factor_conversion or 1),
                "es_perecedero": i.es_perecedero,
                "unidades": unidades_validas(i),
            }
            for i in insumos
        ],
        "proveedores": [{"id_proveedor": p.id_proveedor, "nombre": p.nombre} for p in proveedores],
    }


def registrar_entrada_lote(db: Session, id_usuario: int, id_insumo: int, codigo_lote: Optional[str], id_proveedor: Optional[int],
                           cantidad_ingresada: float, unidad_compra: str, costo_unitario: float,
                           caducidad: Optional[date], numero_factura: Optional[str]) -> dict:
    """RF 4: alta de un lote, conversión a unidad base, movimiento y bitácora en una transacción."""
    try:
        insumo = db.query(Insumo).filter(Insumo.id_insumo == id_insumo).first()
        if not insumo:
            raise NoEncontrado("El insumo seleccionado no existe.")
        if (insumo.estado or "Activo").strip().lower() != "activo":
            raise Conflicto(f"El insumo «{insumo.nombre}» está inactivo. Actívalo en Insumos para poder recibir lotes.")
        validar_numero(cantidad_ingresada, "La cantidad recibida", CANTIDAD_LOTE_MAX)
        if cantidad_ingresada <= 0:
            raise DatosInvalidos("La cantidad recibida debe ser mayor a 0.")
        validar_numero(costo_unitario, "El costo por unidad de compra", COSTO_UNITARIO_MAX, dinero=True)
        if costo_unitario < 0:
            raise DatosInvalidos("El costo por unidad de compra no puede ser negativo.")
        # Proveedor opcional; si se indica debe existir (SQLite no revisa la llave foránea
        # y MySQL la rechazaría con un error de integridad)
        if id_proveedor is not None and db.get(Proveedor, id_proveedor) is None:
            raise DatosInvalidos("El proveedor seleccionado no existe. Elige uno de la lista o deja «Sin proveedor».")
        if insumo.es_perecedero and not caducidad:
            raise DatosInvalidos("Este insumo es perecedero y requiere fecha de caducidad.")
        # RF 4.1: la fecha de caducidad debe ser >= fecha actual
        if caducidad and caducidad < hoy_local():
            raise DatosInvalidos("La fecha de caducidad no puede ser anterior a hoy.")

        nota = normalizar_nota(numero_factura)
        if nota is not None:
            # Se compara en Python (casefold + espacios colapsados): UPPER() de SQLite no
            # convierte acentos y "Remisión" no chocaría con "REMISIÓN".
            existentes = db.query(LoteInsumo.numero_factura).filter(
                LoteInsumo.id_insumo == insumo.id_insumo, LoteInsumo.numero_factura.isnot(None),
            ).all()
            if any(" ".join(n.split()).casefold() == nota.casefold() for (n,) in existentes):
                raise Conflicto(f"La nota de recepción «{nota}» ya está registrada para «{insumo.nombre}».")

        codigo = normalizar_lote(codigo_lote)
        lote_repetido = db.query(LoteInsumo.id_lote).filter(
            LoteInsumo.id_insumo == insumo.id_insumo,
            func.upper(func.trim(LoteInsumo.codigo_lote)) == codigo,
        ).first()
        if lote_repetido:
            raise Conflicto(f"El lote {codigo} ya está registrado para «{insumo.nombre}». Revisa el código del lote.")

        cantidad_convertida = convertir_a_unidad_base(cantidad_ingresada, unidad_compra, insumo)
        if cantidad_convertida > CANTIDAD_LOTE_MAX:
            raise DatosInvalidos(
                f"La cantidad recibida equivale a {cantidad_convertida:,.0f} {insumo.unidad_medida}; el máximo por lote es "
                f"{CANTIDAD_LOTE_MAX:,} {insumo.unidad_medida}. Regístrala en varios lotes."
            )
        nuevo_lote = LoteInsumo(
            id_insumo=insumo.id_insumo,
            codigo_lote=codigo,
            id_proveedor=id_proveedor,
            cantidad_recibida=cantidad_convertida,
            cantidad_disponible=cantidad_convertida,
            costo_unitario=costo_unitario,
            caducidad=caducidad,
            numero_factura=nota,
            estado=LOTE_VIGENTE,
        )
        db.add(nuevo_lote)
        db.flush()
        db.add(MovimientoInventario(
            id_insumo=insumo.id_insumo,
            id_lote=nuevo_lote.id_lote,
            id_usuario=id_usuario,
            tipo_movimiento="Entrada",
            cantidad=cantidad_convertida,
            motivo=f"Recepción del lote {codigo} (#{nuevo_lote.id_lote})" + (f" - Nota: {nota}" if nota else ""),
        ))
        registrar_bitacora(db, id_usuario, "ENTRADA_INSUMO",
                           f"{insumo.nombre} · +{cantidad_convertida:g} {insumo.unidad_medida} · Lote {codigo}"
                           + (f" · Nota {nota}" if nota else ""))
        db.commit()
        db.refresh(nuevo_lote)
        return {
            "mensaje": "Lote registrado correctamente en inventario PEPS",
            "id_lote": nuevo_lote.id_lote,
            "codigo_lote": nuevo_lote.codigo_lote,
            "insumo": insumo.nombre,
            "cantidad_guardada": float(nuevo_lote.cantidad_disponible),
            "unidad_base": insumo.unidad_medida,
        }
    except Exception:
        db.rollback()
        raise


# =====================================================================
# Lotes y caducidades (RF 5, RF 6, RF 6.1)
# =====================================================================
def nivel_alerta(estado: str, dias_restantes: Optional[int]) -> str:
    """caducado | urgente (vence en <= 3 días) | preventivo (4 o 5 días) | ninguno. El frontend solo pinta."""
    if estado == LOTE_CADUCADO:
        return NIVEL_CADUCADO
    if estado != LOTE_VIGENTE or dias_restantes is None:
        return NIVEL_NINGUNO
    if dias_restantes <= DIAS_ALERTA_URGENTE:
        return NIVEL_URGENTE
    if dias_restantes <= DIAS_ALERTA_PREVENTIVA:
        return NIVEL_PREVENTIVO
    return NIVEL_NINGUNO


def listar_lotes(db: Session, incluir_costos: bool) -> dict:
    """Lotes en orden PEPS. incluir_costos=False para el Cajero (RF 11.2: no ve montos)."""
    hoy = hoy_local()   # "vence hoy / mañana" según el calendario del negocio
    sincronizar_caducidades(db, hoy)

    lotes = (
        db.query(LoteInsumo)
        .order_by(LoteInsumo.caducidad.is_(None).asc(), LoteInsumo.caducidad.asc(), LoteInsumo.fecha_entrada.asc())
        .all()
    )
    existencias = existencias_vigentes(db, hoy)   # total vigente del insumo (igual que el semáforo)
    resultado = []
    for l in lotes:
        ins = db.query(Insumo).filter(Insumo.id_insumo == l.id_insumo).first()
        prov = db.query(Proveedor).filter(Proveedor.id_proveedor == l.id_proveedor).first() if l.id_proveedor else None

        disp = float(l.cantidad_disponible)
        estado = estado_lote(l, hoy)   # mismo criterio que la existencia vigente (RF 10)
        dias_restantes = (l.caducidad - hoy).days if l.caducidad is not None else None
        if estado == LOTE_AGOTADO:
            semaforo, dias_restantes, texto_venc = "gris", None, "Sin existencias"
        elif l.caducidad is None:
            semaforo = "verde" if estado == LOTE_VIGENTE else "rojo"
            texto_venc = "No perecedero"
        elif dias_restantes < 0:
            semaforo = "rojo"
            texto_venc = "Venció ayer" if dias_restantes == -1 else f"Venció hace {abs(dias_restantes)} días"
        elif estado == LOTE_CADUCADO:
            semaforo, texto_venc = "rojo", "Bloqueado (Caducado)"
        elif dias_restantes <= DIAS_ALERTA_URGENTE:
            semaforo = "rojo"
            texto_venc = "Vence hoy" if dias_restantes == 0 else ("Vence mañana" if dias_restantes == 1 else f"Vence en {dias_restantes} días")
        elif dias_restantes <= DIAS_ALERTA_PREVENTIVA:
            semaforo, texto_venc = "amarillo", f"Vence en {dias_restantes} días"
        else:
            semaforo, texto_venc = "verde", f"Vence en {dias_restantes} días"

        fila = {
            "id_lote": l.id_lote,
            "codigo_lote": l.codigo_lote,
            "id_insumo": l.id_insumo,
            "insumo": ins.nombre if ins else f"Insumo #{l.id_insumo}",
            "unidad": ins.unidad_medida if ins else "",
            "proveedor": prov.nombre if prov else "Sin proveedor",
            "cantidad_recibida": float(l.cantidad_recibida),
            "cantidad_disponible": disp,
            "caducidad": str(l.caducidad) if l.caducidad else None,
            "dias_restantes": dias_restantes,
            "texto_vencimiento": texto_venc,
            "estado": estado,
            "nivel_alerta": nivel_alerta(estado, dias_restantes),
            "semaforo": semaforo,
            "existencia_vigente_insumo": float(existencias.get(l.id_insumo, 0)),
            "numero_factura": l.numero_factura or "—",
            "fecha_entrada": formato_local(l.fecha_entrada, "%Y-%m-%d %H:%M"),
        }
        if incluir_costos:
            fila["costo_unitario"] = float(l.costo_unitario)
            fila["costo_unitario_base"] = round(costo_por_unidad_base(l, ins), 4)
        resultado.append(fila)
    return {"lotes": resultado}


def resumen_caducidades(db: Session) -> dict:
    """Número del badge de Caducidades: lotes caducados o que vencen en <= 5 días."""
    lotes = listar_lotes(db, incluir_costos=False)["lotes"]
    alertas = [l for l in lotes if l["nivel_alerta"] != NIVEL_NINGUNO]
    return {
        "alertas": len(alertas),
        "caducados": sum(1 for l in alertas if l["nivel_alerta"] == NIVEL_CADUCADO),
        "por_vencer": sum(1 for l in alertas if l["nivel_alerta"] in (NIVEL_URGENTE, NIVEL_PREVENTIVO)),
        "fecha_negocio": str(hoy_local()),
    }


# =====================================================================
# Mermas (RF 11, RF 11.1, RF 11.2, RF 14)
# =====================================================================
def es_administrador(usuario: Optional[Usuario]) -> bool:
    return usuario is not None and "admin" in (usuario.rol or "").lower()


def listar_mermas(db: Session, incluir_costos: bool = True) -> dict:
    mermas = db.query(Merma).order_by(Merma.fecha.desc()).limit(50).all()
    resultado = []
    for m in mermas:
        ins = db.query(Insumo).filter(Insumo.id_insumo == m.id_insumo).first()
        usr = db.query(Usuario).filter(Usuario.id_usuario == m.id_usuario).first()
        lote = db.get(LoteInsumo, m.id_lote) if m.id_lote else None
        fila = {
            "id_merma": m.id_merma,
            "id_lote": m.id_lote,
            "codigo_lote": lote.codigo_lote if lote else None,
            "insumo": ins.nombre if ins else f"Insumo #{m.id_insumo}",
            "unidad": ins.unidad_medida if ins else "",
            "cantidad": float(m.cantidad),
            "motivo": m.motivo,
            "notas": m.notas or "",
            "responsable": f"{usr.nombre_usuario} ({usr.rol})" if usr else f"Usuario #{m.id_usuario}",
            "fecha": formato_local(m.fecha, "%d/%m/%Y %H:%M"),
        }
        if incluir_costos:
            fila["costo_perdida"] = float(m.costo_perdida)
        resultado.append(fila)
    return {"mermas": resultado}


def _calcular_merma(db: Session, id_lote: int, cantidad: float, bloquear: bool = False):
    consulta = db.query(LoteInsumo).filter(LoteInsumo.id_lote == id_lote)
    lote = (consulta.with_for_update() if bloquear else consulta).first()
    if not lote:
        raise NoEncontrado("Lote no encontrado.")
    validar_numero(cantidad, "La cantidad", CANTIDAD_LOTE_MAX)
    if cantidad <= 0 or cantidad > float(lote.cantidad_disponible):
        raise DatosInvalidos("Cantidad inválida o mayor al saldo disponible del lote.")
    ins = db.query(Insumo).filter(Insumo.id_insumo == lote.id_insumo).first()
    costo = round(costo_por_unidad_base(lote, ins) * cantidad, 2)
    validar_dinero_calculado(costo, "El costo de la merma")
    return lote, ins, costo


def previsualizar_merma(db: Session, usuario: Usuario, id_lote: int, cantidad: float) -> dict:
    """
    ¿Esta merma requerirá contraseña de Administrador? El límite vive solo aquí (backend).
    RF 11.1 (SRS v1.2): la contraseña se pide sin importar el rol de quien captura.
    RF 11.2 / RI 4: el costo solo se devuelve al Administrador; el Cajero recibe únicamente el aviso.
    """
    _lote, _ins, costo = _calcular_merma(db, id_lote, cantidad)
    admin = es_administrador(usuario)
    respuesta = {"requiere_autorizacion": costo > LIMITE_MERMA_SIN_AUTORIZACION,
                 "limite": LIMITE_MERMA_SIN_AUTORIZACION}
    if admin:
        respuesta["costo"] = costo
    return respuesta


def _bitacora_aparte(db: Session, id_usuario: int, accion: str, detalle: str) -> None:
    """
    Bitácora de un intento rechazado en su propio commit: la transacción de la merma se
    deshace (rollback), pero el intento queda registrado. Nunca falla (como
    usuario_service._registrar_intento_fallido).
    """
    try:
        db.rollback()
        registrar_bitacora(db, id_usuario, accion, detalle)
        db.commit()
    except Exception:
        db.rollback()


def clave_intentos_merma(id_usuario: int) -> str:
    """Conteo de contraseñas de Administrador fallidas en Mermas, por usuario que captura
    (independiente del conteo del inicio de sesión)."""
    return f"merma:id:{id_usuario}"


def registrar_merma(db: Session, usuario: Usuario, id_lote: int, cantidad: float, motivo: str,
                    notas: Optional[str], password_admin: Optional[str]) -> dict:
    """
    Baja del lote, merma, movimiento y bitácora en una transacción (RF 11, RF 11.1, RF 19).
    La contraseña de Administrador tiene el mismo límite que el login: 5 fallos en 15 min por
    usuario que captura -> 429 (MENSAJE_BLOQUEO) sin aplicar la merma. Cada fallo queda en la
    bitácora (AUTORIZACION_MERMA_FALLIDA; al bloquear, AUTORIZACION_MERMA_BLOQUEADA), nunca la
    contraseña. Una autorización correcta limpia el conteo.
    """
    if motivo not in MOTIVOS_MERMA:
        raise DatosInvalidos("Motivo de merma no válido.")
    id_capturista = usuario.id_usuario
    clave = clave_intentos_merma(id_capturista)
    try:
        lote, ins, costo_perdida = _calcular_merma(db, id_lote, cantidad, bloquear=True)
        id_autorizador = None
        # RF 11.1 (SRS v1.2): Merma > $100.00 MXN requiere contraseña de un Administrador activo,
        # sin importar el rol de quien la captura (también el propio Administrador).
        if costo_perdida > LIMITE_MERMA_SIN_AUTORIZACION:
            if not password_admin:
                raise NoAutorizado("AUTORIZACION_REQUERIDA: Esta merma supera los $100.00 MXN y requiere contraseña de Administrador.")
            # Bloqueado: no se revisa la contraseña (ni la correcta) hasta que pase la ventana
            if intentos_login.esta_bloqueado(clave):
                raise DemasiadosIntentos(intentos_login.MENSAJE_BLOQUEO)
            administradores = (
                db.query(Usuario)
                .filter(func.lower(Usuario.rol).like("%admin%"), func.lower(Usuario.estado) == "activo")
                .all()
            )
            admin = next((a for a in administradores if verificar(password_admin.strip(), a.contrasena)), None)
            if not admin:
                descripcion = (f"{ins.nombre if ins else 'Insumo'} · -{cantidad:g} {ins.unidad_medida if ins else ''} · "
                               f"Lote {lote.codigo_lote} · {motivo}")
                fallos = intentos_login.registrar_fallo(clave)
                # Sin la contraseña escrita; en un commit aparte porque la merma se deshace
                _bitacora_aparte(db, id_capturista, "AUTORIZACION_MERMA_FALLIDA",
                                 f"Contraseña de Administrador incorrecta al autorizar la merma ({descripcion}); "
                                 f"operación anulada (intento {fallos} de {intentos_login.MAX_INTENTOS} en 15 min)")
                if fallos >= intentos_login.MAX_INTENTOS:
                    _bitacora_aparte(db, id_capturista, "AUTORIZACION_MERMA_BLOQUEADA",
                                     f"Autorización de mermas bloqueada 15 min por {fallos} contraseñas "
                                     f"de Administrador incorrectas")
                    raise DemasiadosIntentos(intentos_login.MENSAJE_BLOQUEO)
                # 403 y no 401: el 401 significa "sesión vencida" y el frontend cerraría la sesión
                raise NoAutorizado("Contraseña de Administrador incorrecta. Operación anulada.")
            id_autorizador = admin.id_usuario

        lote.cantidad_disponible = float(lote.cantidad_disponible) - cantidad
        if lote.cantidad_disponible <= 0:
            lote.estado = LOTE_AGOTADO
        db.add(Merma(
            id_lote=lote.id_lote,
            id_insumo=lote.id_insumo,
            id_usuario=usuario.id_usuario,
            autorizado_por=id_autorizador,
            cantidad=cantidad,
            costo_perdida=costo_perdida,
            motivo=motivo,
            notas=(notas or "").strip() or None,
        ))
        db.add(MovimientoInventario(
            id_insumo=lote.id_insumo,
            id_lote=lote.id_lote,
            id_usuario=usuario.id_usuario,
            tipo_movimiento="Merma",
            cantidad=cantidad,
            motivo=f"Merma ({motivo}) - Lote {lote.codigo_lote} (#{lote.id_lote})",
        ))
        registrar_bitacora(db, usuario.id_usuario, "MERMA_REGISTRADA",
                           f"{ins.nombre if ins else 'Insumo'} · -{cantidad:g} {ins.unidad_medida if ins else ''} · "
                           f"Lote {lote.codigo_lote} · {motivo}")
        db.commit()
        if id_autorizador is not None:
            intentos_login.limpiar(clave)      # autorización correcta: el conteo vuelve a cero
        respuesta = {"mensaje": "Merma registrada y descontada del lote."}
        # RF 11.2: el monto de la pérdida solo viaja al Administrador (el Cajero no ve costos)
        if es_administrador(usuario):
            respuesta["costo_perdida"] = costo_perdida
        return respuesta
    except Exception:
        db.rollback()
        raise

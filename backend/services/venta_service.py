import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from models import (
    CorteCaja,
    DetalleConsumoPeps,
    DetalleVenta,
    Insumo,
    LoteInsumo,
    MovimientoInventario,
    Producto,
    Merma,
    Receta,
    Usuario,
    Venta,
)
from services.bitacora import registrar_bitacora
from services.estados import LOTE_AGOTADO, LOTE_CADUCADO, LOTE_VIGENTE
from services.inventario_service import costo_base_decimal, existencias_vigentes, lotes_vigentes
from services.limites import (
    CANTIDAD_VENTA_MAX, EFECTIVO_CORTE_MAX, MONTO_RECIBIDO_MAX, TOTAL_VENTA_MAX, validar_dinero_calculado, validar_numero,
)
from services.tiempo import ahora_utc, hoy_local, iso_local, rango_utc

FORMA_EFECTIVO = "Efectivo"
FORMA_TARJETA = "Tarjeta externa"
ESTADO_COMPLETADA = "completada"
ESTADO_DEVOLUCION_PARCIAL = "devolucion_parcial"   # RF 9: se devolvieron algunos productos
ESTADO_DEVUELTA = "devuelta"                       # RF 9: se devolvieron todos los renglones
ESTADO_CANCELADA = "cancelada"
ESTADOS_ANULADOS = (ESTADO_CANCELADA, ESTADO_DEVUELTA)   # ya no admiten devolución ni cancelación
TIPO_SALIDA_VENTA = "SALIDA_VENTA"
TIPO_ENTRADA_CANCELACION = "ENTRADA_CANCELACION"
TIPO_CANCELACION_A_MERMA = "CANCELACION_A_MERMA"
TIPO_ENTRADA_DEVOLUCION = "ENTRADA_DEVOLUCION"
TIPO_DEVOLUCION_A_MERMA = "DEVOLUCION_A_MERMA"
ROL_ADMIN = "Administrador"

# RF 5 / RF 6: estado del lote (services/estados.py)
MOTIVO_MERMA_CADUCIDAD = "Caducidad"   # del catálogo MOTIVOS_MERMA de inventario_service.py

# RNF 5: la cancelación no usa texto libre, solo motivos de catálogo.
MOTIVOS_CANCELACION = (
    "Error de captura",
    "Devolución del cliente",
    "Producto en mal estado",
)

# Texto del motivo de cada movimiento de venta: "Venta #12 (Lote #3)".
# El origen real de cada descuento está en detalle_consumo_peps; el patrón solo se usa
# para ventas antiguas registradas antes de que existiera esa tabla.
_PATRON_MOV_VENTA = re.compile(r"^Venta #(\d+) \(Lote #(\d+)\)$")

MENSAJE_STOCK = "Inventario insuficiente. No se realizó el cobro."


class ErrorVenta(Exception):
    """Base de los errores de la venta."""


class DatosInvalidos(ErrorVenta):
    """Comanda vacía, pago insuficiente, producto inexistente, etc."""


class NoAutorizado(ErrorVenta):
    """La acción requiere rol Administrador."""


class NoEncontrado(ErrorVenta):
    """La venta no existe."""


class VentaYaCancelada(ErrorVenta):
    """La venta ya estaba cancelada."""


class CobroBloqueadoPorCorte(ErrorVenta):
    """El corte de caja de hoy ya se cerró: no se registran más ventas ese día."""


# Decisión (bug exploratorio 11): UN corte vigente por día y, mientras esté cerrado, el cobro
# de ese día se bloquea. Así el efectivo contado del corte siempre corresponde a todas las
# ventas del día. El Administrador puede REABRIRLO (queda como "reabierto", con bitácora): se
# vuelve a cobrar y el siguiente cierre recalcula con todas las ventas del día.
MENSAJE_CORTE_CERRADO = ("El corte de hoy ya se cerró: no se pueden registrar más ventas hoy. "
                         "El cobro se habilita mañana o si un Administrador reabre el corte (Ventas).")


CORTE_CERRADO, CORTE_REABIERTO = "cerrado", "reabierto"


def _es_cierre_vigente():
    """Cierres que cuentan: estado 'cerrado' (o NULL en bases anteriores). Los reabiertos no."""
    return or_(CorteCaja.estado == CORTE_CERRADO, CorteCaja.estado.is_(None))


def _cierre_vigente(db: Session, fecha: date):
    return db.scalars(select(CorteCaja).where(CorteCaja.fecha_corte == fecha, _es_cierre_vigente())
                      .order_by(CorteCaja.id_corte.desc())).first()


def corte_cerrado(db: Session, fecha: date) -> bool:
    return _cierre_vigente(db, fecha) is not None


class StockInsuficiente(ErrorVenta):
    """Falta algún insumo. 'faltantes' lista qué insumos y cuánto."""

    def __init__(self, faltantes):
        super().__init__(MENSAJE_STOCK)
        self.faltantes = faltantes


def _dec(valor) -> Decimal:
    return valor if isinstance(valor, Decimal) else Decimal(str(valor))


def _dinero(valor) -> Decimal:
    return _dec(valor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _normalizar_forma_pago(texto) -> str:
    t = (texto or "").strip().lower()
    if t == "efectivo":
        return FORMA_EFECTIVO
    if t in ("tarjeta externa", "tarjeta"):
        return FORMA_TARJETA
    raise DatosInvalidos("Forma de pago no válida. Use Efectivo o Tarjeta externa.")


def _actualizar_estado_lote(lote) -> None:
    """RF 5: Agotado al llegar a 0; vuelve a Vigente si recupera existencias."""
    if _dec(lote.cantidad_disponible) <= 0:
        lote.estado = LOTE_AGOTADO
    elif (lote.estado or "") == LOTE_AGOTADO:
        lote.estado = LOTE_VIGENTE


def _lote_caducado(lote, hoy: date) -> bool:
    return (lote.estado or "") == LOTE_CADUCADO or (lote.caducidad is not None and lote.caducidad < hoy)


def _costo_base(lote, insumo) -> Decimal:
    """Costo por unidad base: la convención única vive en inventario_service.costo_base_decimal()."""
    return costo_base_decimal(lote, insumo)


def _stock_vigente_por_insumo(db: Session, hoy: date) -> dict:
    """Existencia vigente por insumo: la misma función que usan Semáforo, Panel y Caducidades."""
    return existencias_vigentes(db, hoy)


def _max_porciones(ingredientes, stock: dict) -> int:
    """Cuántas unidades del producto alcanzan con el stock vigente (0 si no tiene receta)."""
    if not ingredientes:
        return 0
    maximo = None
    for id_insumo, cantidad in ingredientes:
        if cantidad <= 0:
            continue
        alcanza = int(stock.get(id_insumo, Decimal("0")) // cantidad)
        maximo = alcanza if maximo is None else min(maximo, alcanza)
    return max(maximo or 0, 0)


def listar_productos_disponibles(db: Session) -> dict:
    """
    Catálogo de Caja (RI 2). Por producto: receta y max_porciones con el stock
    vigente (lotes Vigentes y no caducados según la fecha del negocio).
    'stock_insumos' permite a caja.js calcular el consumo combinado de la comanda,
    porque varios productos comparten insumos. Es solo ayuda en pantalla: el cobro
    vuelve a validar todo dentro de la transacción.
    """
    hoy = hoy_local()
    productos = db.scalars(
        select(Producto).where(func.lower(Producto.estado) == "activo").order_by(Producto.nombre)
    ).all()

    recetas = defaultdict(list)
    for id_producto, id_insumo, cantidad_necesaria in db.execute(
        select(Receta.id_producto, Receta.id_insumo, Receta.cantidad_necesaria)
    ).all():
        recetas[id_producto].append((id_insumo, _dec(cantidad_necesaria)))

    stock = _stock_vigente_por_insumo(db, hoy)

    resultado = []
    usados = set()
    for p in productos:
        ingredientes = recetas.get(p.id_producto, [])
        usados.update(i for i, _ in ingredientes)
        maximo = _max_porciones(ingredientes, stock)
        resultado.append({
            "id_producto": p.id_producto,
            "nombre": p.nombre,
            "categoria": p.categoria,
            "precio": float(p.precio_venta),
            "disponible": maximo > 0,
            "max_porciones": maximo,
            "receta": [{"id_insumo": i, "cantidad": float(c)} for i, c in ingredientes],
        })
    cerrado = corte_cerrado(db, hoy)
    return {
        "productos": resultado,
        "categorias": categorias_de_caja(resultado),
        # Caja muestra el aviso y deshabilita Cobrar si el corte de hoy ya se cerró
        "corte_cerrado": cerrado,
        "aviso_corte": MENSAJE_CORTE_CERRADO if cerrado else None,
        "stock_insumos": {str(i): float(stock.get(i, Decimal("0"))) for i in sorted(usados)},
    }


# Orden de las pestañas de Caja para las categorías conocidas; las demás van después, por nombre
ORDEN_CATEGORIAS = ("Bebidas calientes", "Bebidas frías", "Alimentos", "Panadería", "Repostería")


def categorias_de_caja(productos: list) -> list:
    """Pestañas de Caja: las categorías de los productos ACTIVOS (sin lista fija: una categoría
    nueva, como Panadería o Repostería, aparece en cuanto tiene un producto activo)."""
    presentes = {(p["categoria"] or "").strip() for p in productos if (p["categoria"] or "").strip()}
    conocidas = [c for c in ORDEN_CATEGORIAS if c in presentes]
    return conocidas + sorted(presentes - set(conocidas), key=str.lower)


def validar_comanda(db: Session, items: list) -> dict:
    """
    RF 7 / RI 2 en el backend: con la comanda actual, cuántas unidades MÁS caben de cada
    producto (los productos comparten insumos) y la comanda ajustada a lo disponible
    (cada renglón, en orden de captura, se reduce al máximo que alcanza; los que no caben
    se quitan). caja.js solo pinta esta respuesta; el cobro vuelve a validar todo.
    """
    hoy = hoy_local()
    productos = {
        p.id_producto: p
        for p in db.scalars(select(Producto).where(func.lower(Producto.estado) == "activo"))
    }
    recetas = defaultdict(list)
    for id_producto, id_insumo, cantidad_necesaria in db.execute(
        select(Receta.id_producto, Receta.id_insumo, Receta.cantidad_necesaria)
    ).all():
        recetas[id_producto].append((id_insumo, _dec(cantidad_necesaria)))
    stock = _stock_vigente_por_insumo(db, hoy)

    pedido = []   # [(id_producto, cantidad)] en orden, sin repetir producto
    vistos = {}
    for item in items or []:
        id_producto, cantidad = int(item["id_producto"]), int(item["cantidad"])
        if cantidad <= 0:
            continue
        if id_producto in vistos:
            pedido[vistos[id_producto]] = (id_producto, pedido[vistos[id_producto]][1] + cantidad)
        else:
            vistos[id_producto] = len(pedido)
            pedido.append((id_producto, cantidad))

    def restante(consumo):
        return {i: stock.get(i, Decimal("0")) - consumo.get(i, Decimal("0")) for i in set(stock) | set(consumo)}

    # Comanda ajustada a lo disponible, en orden de captura
    consumo = defaultdict(Decimal)
    ajustada, cambios = [], []
    for id_producto, cantidad in pedido:
        producto = productos.get(id_producto)
        caben = min(cantidad, _max_porciones(recetas.get(id_producto, []), restante(consumo))) if producto else 0
        if caben > 0:
            ajustada.append({"id_producto": id_producto, "cantidad": caben})
            for id_insumo, cant in recetas[id_producto]:
                consumo[id_insumo] += cant * caben
        if caben < cantidad:
            cambios.append({"id_producto": id_producto, "nombre": producto.nombre if producto else f"Producto #{id_producto}",
                            "antes": cantidad, "despues": caben})

    # Cuántas más caben de cada producto con lo que ya lleva la comanda completa
    consumo_total = defaultdict(Decimal)
    for id_producto, cantidad in pedido:
        for id_insumo, cant in recetas.get(id_producto, []):
            consumo_total[id_insumo] += cant * cantidad
    sobra = restante(consumo_total)
    disponibilidad = {}
    for id_producto in productos:
        maximo = max(_max_porciones(recetas.get(id_producto, []), sobra), 0)
        disponibilidad[str(id_producto)] = {"max_adicional": maximo, "disponible": maximo > 0}

    return {
        "productos": disponibilidad,
        "comanda_valida": not cambios,
        "ajustada": ajustada,
        "cambios": cambios,
    }


def registrar_venta(db: Session, id_usuario: int, forma_pago: str, monto_recibido, items: list) -> dict:
    forma = _normalizar_forma_pago(forma_pago)

    pedido = defaultdict(int)
    for item in items or []:
        cantidad = int(item["cantidad"])
        if cantidad <= 0:
            raise DatosInvalidos("Las cantidades deben ser mayores a cero.")
        pedido[int(item["id_producto"])] += cantidad
    if not pedido:
        raise DatosInvalidos("La comanda está vacía.")
    if max(pedido.values()) > CANTIDAD_VENTA_MAX:
        raise DatosInvalidos(f"La cantidad de un producto no puede ser mayor a {CANTIDAD_VENTA_MAX} por venta.")
    if forma == FORMA_EFECTIVO and monto_recibido is not None:
        validar_numero(monto_recibido, "El monto recibido", MONTO_RECIBIDO_MAX, dinero=True)

    hoy = hoy_local()

    try:
        # 0. Con el corte de hoy cerrado no se cobra (dentro de la transacción del cobro)
        if corte_cerrado(db, hoy):
            raise CobroBloqueadoPorCorte(MENSAJE_CORTE_CERRADO)

        # 1. Productos y total desde BD
        productos = {
            p.id_producto: p
            for p in db.scalars(select(Producto).where(Producto.id_producto.in_(list(pedido))))
        }
        for id_producto in pedido:
            producto = productos.get(id_producto)
            if producto is None or (producto.estado or "").lower() != "activo":
                raise DatosInvalidos(f"El producto {id_producto} no existe o no está disponible.")

        total = _dinero(sum(_dec(productos[i].precio_venta) * c for i, c in pedido.items()))
        if total > Decimal(str(TOTAL_VENTA_MAX)):
            raise DatosInvalidos(f"El total de la venta no puede ser mayor a ${TOTAL_VENTA_MAX:,.2f}. Divide la comanda.")

        # 2. Validación de pago
        if forma == FORMA_EFECTIVO:
            if monto_recibido is None or _dinero(monto_recibido) < total:
                raise DatosInvalidos("El monto recibido es menor al total a cobrar.")
            monto = _dinero(monto_recibido)
            cambio = monto - total
        else:
            monto = total
            cambio = Decimal("0.00")

        # 3. Explosión de recetas
        recetas = db.scalars(select(Receta).where(Receta.id_producto.in_(list(pedido)))).all()
        con_receta = {r.id_producto for r in recetas}
        sin_receta = [productos[i].nombre for i in pedido if i not in con_receta]
        if sin_receta:
            raise DatosInvalidos("Productos sin receta registrada: " + ", ".join(sin_receta) + ".")

        requerido = defaultdict(Decimal)
        for r in recetas:
            requerido[r.id_insumo] += _dec(r.cantidad_necesaria) * pedido[r.id_producto]

        # 4. Validar existencias PEPS (caducidad más próxima y entrada más antigua primero)
        lotes_por_insumo = {}
        faltantes = []
        for id_insumo in sorted(requerido):
            necesario = requerido[id_insumo]
            lotes = lotes_vigentes(db, id_insumo, hoy, bloquear=True)
            lotes_por_insumo[id_insumo] = lotes
            disponible = sum((_dec(l.cantidad_disponible) for l in lotes), Decimal("0"))

            if disponible < necesario:
                insumo = db.get(Insumo, id_insumo)
                faltantes.append({
                    "insumo": insumo.nombre if insumo else str(id_insumo),
                    "unidad": getattr(insumo, "unidad_medida", None),
                    "necesario": float(necesario),
                    "disponible": float(disponible),
                })

        if faltantes:
            raise StockInsuficiente(faltantes)

        # 5. Guardar Venta, Detalles, consumo PEPS y Movimientos (una sola transacción)
        ahora = ahora_utc()
        venta = Venta(
            id_usuario=id_usuario,
            total=total,
            forma_pago=forma,
            monto_recibido=monto,
            cambio=cambio,
            estado=ESTADO_COMPLETADA,
            fecha_emision_ticket=ahora,
        )
        db.add(venta)
        db.flush()

        recetas_por_producto = defaultdict(list)
        for r in recetas:
            recetas_por_producto[r.id_producto].append(r)

        detalles = []
        for id_producto, cantidad in pedido.items():
            producto = productos[id_producto]
            precio = _dinero(producto.precio_venta)
            subtotal = _dinero(precio * cantidad)
            detalle = DetalleVenta(
                id_venta=venta.id_venta,
                id_producto=id_producto,
                cantidad=cantidad,
                precio_unitario=precio,
                subtotal=subtotal,
            )
            db.add(detalle)
            db.flush()
            detalles.append({
                "id_producto": id_producto,
                "nombre": producto.nombre,
                "cantidad": cantidad,
                "precio_unitario": float(precio),
                "subtotal": float(subtotal),
            })

            # Descuento PEPS de cada insumo de la receta, ligado a este renglón de venta
            for r in recetas_por_producto[id_producto]:
                insumo = db.get(Insumo, r.id_insumo)
                restante = _dec(r.cantidad_necesaria) * cantidad
                for lote in lotes_por_insumo[r.id_insumo]:
                    if restante <= 0:
                        break
                    saldo = _dec(lote.cantidad_disponible)
                    if saldo <= 0:
                        continue
                    tomar = min(saldo, restante)
                    restante -= tomar
                    lote.cantidad_disponible = saldo - tomar
                    _actualizar_estado_lote(lote)
                    db.add(DetalleConsumoPeps(
                        id_detalle_venta=detalle.id_detalle,
                        id_lote=lote.id_lote,
                        cantidad_descontada=tomar,
                        costo_aplicado=_dinero(validar_dinero_calculado(tomar * _costo_base(lote, insumo), "El costo de los insumos")),
                    ))
                    db.add(MovimientoInventario(
                        id_insumo=r.id_insumo,
                        id_lote=lote.id_lote,
                        id_venta=venta.id_venta,
                        id_usuario=id_usuario,
                        tipo_movimiento=TIPO_SALIDA_VENTA,
                        cantidad=tomar,
                        motivo=f"Venta #{venta.id_venta} (Lote #{lote.id_lote})",
                        fecha_movimiento=ahora,
                    ))

        registrar_bitacora(
            db, id_usuario, "VENTA_REGISTRADA",
            f"Venta #{venta.id_venta} · ${total:.2f} · {forma} · {sum(pedido.values())} artículo(s)",
        )

        db.commit()
        db.refresh(venta)

        return {
            "id_venta": venta.id_venta,
            "fecha": iso_local(ahora),
            "forma_pago": forma,
            "total": float(total),
            "monto_recibido": float(monto),
            "cambio": float(cambio),
            "detalles": detalles,
        }

    except Exception:
        db.rollback()
        raise

# =====================================================================
# RF 3 — Historial: la venta conserva precio e insumos usados
# =====================================================================
def _consumos_de_venta(db: Session, id_venta: int, bloquear: bool = False) -> list:
    """
    Lo que se descontó de cada lote: [(id_insumo, id_lote, cantidad, costo_aplicado)].
    Fuente: detalle_consumo_peps. Para ventas anteriores a esa tabla se usan los
    movimientos SALIDA_VENTA (costo_aplicado = None).
    """
    filas = _consumos_por_detalle(db, id_venta)
    if filas:
        return [(i, l, c, costo) for _d, i, l, c, costo in filas]
    return [(m.id_insumo, id_lote, _dec(m.cantidad), None) for m, id_lote in _movimientos_de_venta(db, id_venta)]


def _consumos_por_detalle(db: Session, id_venta: int) -> list:
    """[(id_detalle, id_insumo, id_lote, cantidad_descontada, costo_aplicado)] desde detalle_consumo_peps."""
    filas = db.execute(
        select(DetalleConsumoPeps.id_detalle_venta, LoteInsumo.id_insumo, DetalleConsumoPeps.id_lote,
               DetalleConsumoPeps.cantidad_descontada, DetalleConsumoPeps.costo_aplicado)
        .join(DetalleVenta, DetalleVenta.id_detalle == DetalleConsumoPeps.id_detalle_venta)
        .join(LoteInsumo, LoteInsumo.id_lote == DetalleConsumoPeps.id_lote)
        .where(DetalleVenta.id_venta == id_venta)
        .order_by(DetalleConsumoPeps.id_consumo)
    ).all()
    return [(d, i, l, _dec(c), _dec(costo)) for d, i, l, c, costo in filas]


def _movimientos_de_venta(db: Session, id_venta: int) -> list:
    """(Ventas antiguas) Salidas de inventario de la venta, con el lote tomado del motivo."""
    movs = db.scalars(
        select(MovimientoInventario)
        .where(
            MovimientoInventario.tipo_movimiento == TIPO_SALIDA_VENTA,
            MovimientoInventario.motivo.like(f"Venta #{id_venta} (Lote #%"),
        )
        .order_by(MovimientoInventario.id_movimiento)
    ).all()
    resultado = []
    for m in movs:
        coincide = _PATRON_MOV_VENTA.match(m.motivo or "")
        if coincide and int(coincide.group(1)) == id_venta:
            resultado.append((m, int(coincide.group(2))))
    return resultado


def total_neto(venta: Venta) -> Decimal:
    """Ventas netas de un ticket (RF 9): 0 si se canceló; si no, total - total_devuelto."""
    if (venta.estado or "").lower() == ESTADO_CANCELADA:
        return Decimal("0.00")
    return _dinero(_dec(venta.total) - _dec(venta.total_devuelto or 0))


def deducciones(venta: Venta) -> Decimal:
    """Lo que se restó del ticket por cancelación o devoluciones (total - neto)."""
    return _dinero(_dec(venta.total) - total_neto(venta))


def _venta_a_dict(db: Session, venta: Venta, con_insumos: bool) -> dict:
    detalles = []
    for d in db.scalars(select(DetalleVenta).where(DetalleVenta.id_venta == venta.id_venta).order_by(DetalleVenta.id_detalle)):
        producto = db.get(Producto, d.id_producto)
        detalles.append({
            "id_detalle": d.id_detalle,
            "id_producto": d.id_producto,
            "nombre": producto.nombre if producto else f"Producto #{d.id_producto}",
            "cantidad": d.cantidad,
            "cantidad_devuelta": d.cantidad_devuelta or 0,
            "precio_unitario": float(d.precio_unitario),   # precio del día de la venta
            "subtotal": float(d.subtotal),
        })
    usuario = db.get(Usuario, venta.id_usuario)
    datos = {
        "id_venta": venta.id_venta,
        "fecha": iso_local(venta.fecha_emision_ticket),   # hora del negocio con desfase
        "usuario": usuario.nombre_usuario if usuario else str(venta.id_usuario),
        "forma_pago": venta.forma_pago,
        "total": float(venta.total),
        "total_devuelto": float(venta.total_devuelto or 0),
        "total_neto": float(total_neto(venta)),
        "monto_recibido": float(venta.monto_recibido),
        "cambio": float(venta.cambio),
        "estado": venta.estado,
        "detalles": detalles,
    }
    if con_insumos:
        # Lo que realmente se descontó (receta vigente al momento de vender).
        consumidos = defaultdict(Decimal)
        por_lote = defaultdict(lambda: defaultdict(Decimal))   # id_insumo -> id_lote -> cantidad
        for id_insumo, id_lote, cantidad, _costo in _consumos_de_venta(db, venta.id_venta):
            consumidos[id_insumo] += cantidad
            por_lote[id_insumo][id_lote] += cantidad
        datos["insumos_consumidos"] = []
        for id_insumo, cantidad in consumidos.items():
            insumo = db.get(Insumo, id_insumo)
            lotes = []
            for id_lote, cant_lote in por_lote[id_insumo].items():
                lote = db.get(LoteInsumo, id_lote)
                lotes.append({"id_lote": id_lote, "codigo_lote": lote.codigo_lote if lote else f"#{id_lote}",
                              "cantidad": float(cant_lote)})
            datos["insumos_consumidos"].append({
                "id_insumo": id_insumo,
                "insumo": insumo.nombre if insumo else str(id_insumo),
                "unidad": insumo.unidad_medida if insumo else None,
                "cantidad": float(cantidad),
                "lotes": lotes,   # consumo PEPS: de qué lote salió cada parte (RF 4, RF 5)
            })
    return datos


def _consulta_ventas(fecha: date = None):
    consulta = select(Venta)
    if fecha is not None:
        # 'fecha' es un día de calendario del negocio; se compara su rango en UTC
        inicio, fin = rango_utc(fecha)
        consulta = consulta.where(Venta.fecha_emision_ticket >= inicio, Venta.fecha_emision_ticket < fin)
    return consulta


def _ventas_filtradas(fecha: date = None, limite: int = 100):
    """
    Con fecha: TODAS las ventas de ese día del negocio (sin límite), para que la lista y
    las tarjetas cuadren con el corte de caja y el reporte de ventas. Sin fecha: las
    últimas `limite` ventas (botón "Últimas 100").
    """
    consulta = _consulta_ventas(fecha).order_by(Venta.id_venta.desc())
    return consulta if fecha is not None else consulta.limit(limite)


def listar_ventas(db: Session, fecha: date = None, limite: int = 100) -> list:
    return [_venta_a_dict(db, v, con_insumos=False) for v in db.scalars(_ventas_filtradas(fecha, limite))]


def resumen_ventas(db: Session, fecha: date = None, limite: int = 100) -> dict:
    """
    Tarjetas del historial (mismas ventas que listar_ventas): brutas, cancelaciones y
    devoluciones, y netas = brutas - cancelaciones - devoluciones (RF 9).
    Con fecha se calculan siempre con todas las ventas del día (sin límite).
    """
    ventas = db.scalars(_ventas_filtradas(fecha, limite)).all()
    brutas = sum((_dec(v.total) for v in ventas), Decimal("0"))
    menos = sum((deducciones(v) for v in ventas), Decimal("0"))
    return {
        "fecha": str(fecha) if fecha else None,
        "tickets": len(ventas),
        "brutas": float(_dinero(brutas)),
        "cancelaciones_devoluciones": float(_dinero(menos)),
        "netas": float(_dinero(brutas - menos)),
    }


def obtener_venta(db: Session, id_venta: int) -> dict:
    venta = db.get(Venta, id_venta)
    if venta is None:
        raise NoEncontrado(f"La venta #{id_venta} no existe.")
    return _venta_a_dict(db, venta, con_insumos=True)


# =====================================================================
# RF 9 — Cancelación y devolución de productos (solo Administrador)
# =====================================================================
def _validar_admin(db: Session, id_usuario: int, accion: str) -> None:
    usuario = db.get(Usuario, id_usuario)
    if (
        usuario is None
        or (usuario.rol or "").strip().lower() != ROL_ADMIN.lower()
        or (usuario.estado or "Activo").strip().lower() != "activo"
    ):
        raise NoAutorizado(f"Solo un Administrador puede {accion}.")


def _restituir(db: Session, venta: Venta, id_usuario: int, partes: list, hoy: date, ahora,
               tipo_entrada: str, tipo_merma: str, etiqueta: str) -> tuple:
    """
    Lógica común de cancelar_venta y devolver_productos.
    partes = [(id_insumo, id_lote, cantidad, costo_aplicado | None)].
    Cada cantidad regresa a su MISMO lote si sigue vigente; si el lote ya caducó, se
    registra como merma automática con motivo "Caducidad". Registra los movimientos.
    No hace commit: lo hace quien llama, dentro de su transacción (RNF 6).
    """
    restituidos, a_merma = [], []
    for id_insumo, id_lote, cantidad, costo_aplicado in partes:
        if cantidad <= 0:
            continue
        lote = db.get(LoteInsumo, id_lote, with_for_update=True)
        caducado = lote is None or _lote_caducado(lote, hoy)
        codigo = lote.codigo_lote if lote is not None else f"#{id_lote}"

        if not caducado:
            # Regresa exactamente lo que salió de este lote y lo reactiva
            lote.cantidad_disponible = _dec(lote.cantidad_disponible) + cantidad
            lote.estado = LOTE_VIGENTE
            db.add(MovimientoInventario(
                id_insumo=id_insumo,
                id_lote=id_lote,
                id_venta=venta.id_venta,
                id_usuario=id_usuario,
                tipo_movimiento=tipo_entrada,
                cantidad=cantidad,
                motivo=f"{etiqueta} venta #{venta.id_venta} (Lote {codigo})",
                fecha_movimiento=ahora,
            ))
            restituidos.append({"id_lote": id_lote, "codigo_lote": codigo, "id_insumo": id_insumo, "cantidad": float(cantidad)})
        else:
            # El lote ya caducó: la cantidad devuelta se pierde como merma
            if costo_aplicado is not None:
                costo_perdida = _dinero(costo_aplicado)
            elif lote is not None:
                costo_perdida = _dinero(validar_dinero_calculado(cantidad * _costo_base(lote, db.get(Insumo, id_insumo)),
                                                                 "El costo de la merma por devolución"))
            else:
                costo_perdida = Decimal("0.00")
            if lote is not None and _dec(lote.cantidad_disponible) > 0:
                lote.estado = LOTE_CADUCADO
            db.add(Merma(
                id_insumo=id_insumo,
                id_lote=id_lote if lote is not None else None,
                id_usuario=id_usuario,
                autorizado_por=id_usuario,
                cantidad=cantidad,
                costo_perdida=costo_perdida,
                motivo=MOTIVO_MERMA_CADUCIDAD,
                notas=f"{etiqueta} venta #{venta.id_venta}: lote {codigo} caducado",
                fecha=ahora,
            ))
            db.add(MovimientoInventario(
                id_insumo=id_insumo,
                id_lote=id_lote if lote is not None else None,
                id_venta=venta.id_venta,
                id_usuario=id_usuario,
                tipo_movimiento=tipo_merma,
                cantidad=cantidad,
                motivo=f"{etiqueta} venta #{venta.id_venta} (Lote {codigo} caducado)",
                fecha_movimiento=ahora,
            ))
            a_merma.append({"id_lote": id_lote, "codigo_lote": codigo, "id_insumo": id_insumo, "cantidad": float(cantidad),
                            "costo_perdida": float(costo_perdida)})
    return restituidos, a_merma


def _proporcion(valor: Decimal, antes: int, despues: int, total: int) -> Decimal:
    """Parte de 'valor' que corresponde a las unidades (antes, despues] de un renglón de 'total' unidades.
    Acumulada sin redondeos sueltos: al devolver todo se restituye exactamente lo descontado."""
    acumulado = lambda n: (valor * n / total).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)  # noqa: E731
    return acumulado(despues) - acumulado(antes)


def cancelar_venta(db: Session, id_venta: int, id_usuario: int, motivo: str) -> dict:
    """
    No borra la venta: cambia su estado a 'cancelada'.
    Regresa a su lote lo que aún no se había devuelto (si hubo devoluciones parciales,
    solo las unidades restantes); si el lote ya caducó, esa cantidad se registra como merma.
    Todo en una sola transacción (RNF 6).
    """
    if motivo not in MOTIVOS_CANCELACION:
        raise DatosInvalidos("Motivo de cancelación no válido.")

    hoy = hoy_local()
    try:
        _validar_admin(db, id_usuario, "cancelar ventas")

        venta = db.get(Venta, id_venta, with_for_update=True)
        if venta is None:
            raise NoEncontrado(f"La venta #{id_venta} no existe.")
        if (venta.estado or "").lower() == ESTADO_CANCELADA:
            raise VentaYaCancelada(f"La venta #{id_venta} ya estaba cancelada.")
        if (venta.estado or "").lower() == ESTADO_DEVUELTA:
            raise VentaYaCancelada(f"La venta #{id_venta} ya se devolvió por completo.")
        # SRS v1.3 RF 9: solo se cancela una venta Finalizada; a una con devolución se le
        # puede seguir devolviendo (devolver_productos), pero no cancelar (CP-FUN-09).
        if (venta.estado or "").lower() == ESTADO_DEVOLUCION_PARCIAL:
            raise VentaYaCancelada(f"La venta #{id_venta} ya tiene devoluciones; para regresar el resto usa «Devolver».")

        detalles = {d.id_detalle: d for d in db.scalars(select(DetalleVenta).where(DetalleVenta.id_venta == id_venta))}
        por_detalle = _consumos_por_detalle(db, id_venta)
        if por_detalle:
            partes = []
            for id_detalle, id_insumo, id_lote, cantidad, costo in por_detalle:
                d = detalles[id_detalle]
                devueltas = d.cantidad_devuelta or 0
                partes.append((id_insumo, id_lote, _proporcion(cantidad, devueltas, d.cantidad, d.cantidad),
                               _proporcion(costo, devueltas, d.cantidad, d.cantidad)))
        else:
            partes = _consumos_de_venta(db, id_venta)   # ventas antiguas (sin devoluciones posibles)

        restituidos, a_merma = _restituir(db, venta, id_usuario, partes, hoy, ahora_utc(),
                                          TIPO_ENTRADA_CANCELACION, TIPO_CANCELACION_A_MERMA, f"Cancelación ({motivo})")

        venta.estado = ESTADO_CANCELADA
        registrar_bitacora(
            db, id_usuario, "VENTA_CANCELADA",
            f"Venta #{id_venta} · ${_dec(venta.total):.2f} · Motivo: {motivo} · "
            f"{len(restituidos)} lote(s) restituido(s), {len(a_merma)} a merma",
        )
        db.commit()

        return {
            "id_venta": id_venta,
            "estado": ESTADO_CANCELADA,
            "motivo": motivo,
            "restituidos": restituidos,
            "enviados_a_merma": a_merma,
        }
    except Exception:
        db.rollback()
        raise


def devolver_productos(db: Session, id_venta: int, id_usuario: int, motivo: str, renglones: list) -> dict:
    """
    RF 9: devuelve productos específicos de una venta finalizada (solo Administrador).
    renglones = [{"id_detalle": int, "cantidad": int}]. Por cada unidad devuelta regresa a
    los lotes de origen la parte proporcional de detalle_consumo_peps; si el lote caducó,
    va a merma. La venta no se elimina: queda 'devolucion_parcial' o, si ya se devolvió
    todo, 'devuelta'. Todo en una sola transacción con la venta bloqueada (RNF 6).
    """
    if motivo not in MOTIVOS_CANCELACION:
        raise DatosInvalidos("Motivo de devolución no válido.")
    pedido = defaultdict(int)
    for r in renglones or []:
        cantidad = int(r["cantidad"])
        if cantidad <= 0:
            raise DatosInvalidos("Las cantidades a devolver deben ser mayores a cero.")
        pedido[int(r["id_detalle"])] += cantidad
    if not pedido:
        raise DatosInvalidos("Elige al menos un producto para devolver.")

    hoy = hoy_local()
    try:
        _validar_admin(db, id_usuario, "devolver productos")

        venta = db.get(Venta, id_venta, with_for_update=True)
        if venta is None:
            raise NoEncontrado(f"La venta #{id_venta} no existe.")
        if (venta.estado or "").lower() == ESTADO_CANCELADA:
            raise VentaYaCancelada(f"La venta #{id_venta} está cancelada; no admite devoluciones.")
        if (venta.estado or "").lower() == ESTADO_DEVUELTA:
            raise VentaYaCancelada(f"La venta #{id_venta} ya se devolvió por completo.")

        detalles = {d.id_detalle: d for d in db.scalars(
            select(DetalleVenta).where(DetalleVenta.id_venta == id_venta).with_for_update())}
        consumos = defaultdict(list)
        for id_detalle, id_insumo, id_lote, cantidad, costo in _consumos_por_detalle(db, id_venta):
            consumos[id_detalle].append((id_insumo, id_lote, cantidad, costo))
        if not consumos:
            raise DatosInvalidos("Esta venta es anterior al registro de consumo por lote; usa «Cancelar venta».")

        partes, devueltos, monto = [], [], Decimal("0.00")
        for id_detalle, unidades in pedido.items():
            d = detalles.get(id_detalle)
            if d is None:
                raise DatosInvalidos("Uno de los productos elegidos no pertenece a esta venta.")
            producto = db.get(Producto, d.id_producto)
            nombre = producto.nombre if producto else f"Producto #{d.id_producto}"
            antes = d.cantidad_devuelta or 0
            restantes = d.cantidad - antes
            if unidades > restantes:
                raise DatosInvalidos(
                    f"De «{nombre}» solo quedan {restantes} por devolver (se vendieron {d.cantidad})."
                )
            despues = antes + unidades
            for id_insumo, id_lote, cantidad, costo in consumos[id_detalle]:
                partes.append((id_insumo, id_lote, _proporcion(cantidad, antes, despues, d.cantidad),
                               _proporcion(costo, antes, despues, d.cantidad)))
            d.cantidad_devuelta = despues
            importe = _dinero(_dec(d.precio_unitario) * unidades)
            monto += importe
            devueltos.append({"id_detalle": id_detalle, "producto": nombre, "cantidad": unidades, "importe": float(importe)})

        restituidos, a_merma = _restituir(db, venta, id_usuario, partes, hoy, ahora_utc(),
                                          TIPO_ENTRADA_DEVOLUCION, TIPO_DEVOLUCION_A_MERMA, f"Devolución ({motivo})")

        venta.total_devuelto = _dinero(_dec(venta.total_devuelto or 0) + monto)
        todo = all((d.cantidad_devuelta or 0) >= d.cantidad for d in detalles.values())
        venta.estado = ESTADO_DEVUELTA if todo else ESTADO_DEVOLUCION_PARCIAL
        registrar_bitacora(
            db, id_usuario, "VENTA_DEVOLUCION",
            f"Venta #{id_venta} · Devuelto ${monto:.2f} ("
            + ", ".join(f"{x['cantidad']} {x['producto']}" for x in devueltos)
            + f") · Motivo: {motivo} · {len(restituidos)} lote(s) restituido(s), {len(a_merma)} a merma",
        )
        db.commit()

        resultado = obtener_venta(db, id_venta)
        resultado.update({
            "motivo": motivo,
            "devueltos": devueltos,
            "monto_devuelto": float(monto),
            "restituidos": restituidos,
            "enviados_a_merma": a_merma,
        })
        return resultado
    except Exception:
        db.rollback()
        raise


# =====================================================================
# Corte de caja (efectivo del día)
# =====================================================================
class CorteYaCerrado(ErrorVenta):
    """El corte de ese día ya se cerró."""


class CorteNoCerrado(ErrorVenta):
    """Se pidió reabrir un corte que no está cerrado."""


def calcular_corte(db: Session, fecha: date) -> dict:
    """
    Efectivo esperado del día (fecha del negocio, por fecha de la venta):
      ventas en efectivo - cancelaciones en efectivo - devoluciones en efectivo.
    """
    ventas = db.scalars(_consulta_ventas(fecha).where(Venta.forma_pago == FORMA_EFECTIVO)).all()
    brutas = sum((_dec(v.total) for v in ventas), Decimal("0"))
    canceladas = sum((_dec(v.total) - _dec(v.total_devuelto or 0) for v in ventas
                      if (v.estado or "").lower() == ESTADO_CANCELADA), Decimal("0"))
    devoluciones = sum((_dec(v.total_devuelto or 0) for v in ventas), Decimal("0"))
    otras = db.scalars(_consulta_ventas(fecha).where(Venta.forma_pago != FORMA_EFECTIVO)).all()
    cierre = _cierre_vigente(db, fecha)
    reaperturas = db.scalar(select(func.count(CorteCaja.id_corte)).where(
        CorteCaja.fecha_corte == fecha, CorteCaja.estado == CORTE_REABIERTO)) or 0
    datos = {
        "fecha": str(fecha),
        "tickets_efectivo": len(ventas),
        "ventas_efectivo": float(_dinero(brutas)),
        "cancelaciones_efectivo": float(_dinero(canceladas)),
        "devoluciones_efectivo": float(_dinero(devoluciones)),
        "efectivo_esperado": float(_dinero(brutas - canceladas - devoluciones)),
        "ventas_tarjeta_netas": float(_dinero(sum((total_neto(v) for v in otras), Decimal("0")))),
        "cerrado": None,
        "reaperturas": int(reaperturas),   # veces que el Administrador reabrió el corte de ese día
    }
    if cierre is not None:
        responsable = db.get(Usuario, cierre.id_usuario)
        datos["cerrado"] = {
            "id_corte": cierre.id_corte,
            "efectivo_esperado": float(cierre.efectivo_esperado),
            "efectivo_fisico": float(cierre.efectivo_fisico),
            "diferencia": float(cierre.diferencia),
            "responsable": responsable.nombre_usuario if responsable else str(cierre.id_usuario),
            "fecha_cierre": iso_local(cierre.fecha_cierre),
        }
    return datos


def cerrar_corte(db: Session, fecha: date, id_usuario: int, efectivo_fisico) -> dict:
    """Guarda el corte del día con el efectivo contado y la diferencia; uno por día. Bitácora incluida."""
    if fecha > hoy_local():
        raise DatosInvalidos("No se puede cerrar el corte de un día que aún no llega.")
    validar_numero(efectivo_fisico, "El efectivo contado", EFECTIVO_CORTE_MAX, dinero=True)
    fisico = _dinero(efectivo_fisico)
    if fisico < 0:
        raise DatosInvalidos("El efectivo contado no puede ser negativo.")
    try:
        datos = calcular_corte(db, fecha)
        if datos["cerrado"] is not None:
            raise CorteYaCerrado(f"El corte del {fecha:%d/%m/%Y} ya se cerró.")
        esperado = _dinero(datos["efectivo_esperado"])
        diferencia = fisico - esperado
        ahora = ahora_utc()
        db.add(CorteCaja(
            id_usuario=id_usuario,
            fecha_corte=fecha,
            ventas_efectivo=_dinero(datos["ventas_efectivo"]),
            cancelaciones_efectivo=_dinero(datos["cancelaciones_efectivo"]),
            devoluciones_efectivo=_dinero(datos["devoluciones_efectivo"]),
            efectivo_esperado=esperado,
            efectivo_fisico=fisico,
            diferencia=diferencia,
            estado=CORTE_CERRADO,
            fecha_inicio=rango_utc(fecha)[0],
            fecha_cierre=ahora,
        ))
        registrar_bitacora(
            db, id_usuario, "CORTE_CAJA",
            f"Corte del {fecha:%d/%m/%Y} · Esperado ${esperado:.2f} · Contado ${fisico:.2f} · Diferencia ${diferencia:.2f}",
        )
        db.commit()
        return calcular_corte(db, fecha)
    except Exception:
        db.rollback()
        raise


def reabrir_corte(db: Session, fecha: date, id_usuario: int) -> dict:
    """
    Solo Administrador. El cierre vigente del día queda como "reabierto" (se conserva para la
    auditoría, con sus montos) y se registra en la bitácora. Desde ese momento Caja vuelve a
    cobrar ese día y el siguiente cierre recalcula con todas las ventas del día.
    """
    _validar_admin(db, id_usuario, "reabrir el corte de caja")
    try:
        cierre = _cierre_vigente(db, fecha)
        if cierre is None:
            raise CorteNoCerrado(f"El corte del {fecha:%d/%m/%Y} no está cerrado; no hay nada que reabrir.")
        cierre.estado = CORTE_REABIERTO
        registrar_bitacora(
            db, id_usuario, "CORTE_REABIERTO",
            f"Corte del {fecha:%d/%m/%Y} reabierto (cierre #{cierre.id_corte}: esperado ${_dec(cierre.efectivo_esperado):.2f}, "
            f"contado ${_dec(cierre.efectivo_fisico):.2f}, diferencia ${_dec(cierre.diferencia):.2f}). "
            "Se puede volver a cobrar ese día; el próximo cierre recalcula con todas las ventas.",
        )
        db.commit()
        return calcular_corte(db, fecha)
    except Exception:
        db.rollback()
        raise

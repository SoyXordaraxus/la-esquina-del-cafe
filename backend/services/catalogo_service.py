"""
Servicio de catálogos (capa de Servicios, Diseño v2.1 Fig. 1): insumos (RF 2) y
productos con su receta (RF 3), con las reglas de RF 14 y RNF 5.

  - Editar no toca el estado; Desactivar/Activar es una operación aparte.
  - Eliminar solo si no hay historial; si lo hay -> Conflicto (409) que sugiere Desactivar.
  - Un producto activo no puede llevar insumos inactivos en su receta.
Cada escritura va en una transacción con su bitácora. Los datos de entrada llegan ya
validados por el controlador (cualquier objeto con los atributos del esquema).
"""
from typing import List, Optional

from sqlalchemy.orm import Session

from models import (
    AlertaInventario, DetalleVenta, Insumo, LoteInsumo, Merma, MovimientoInventario,
    Producto, Receta, Usuario,
)
from services.bitacora import registrar_bitacora
from services.errores import Conflicto, DatosInvalidos, NoEncontrado
from services.limites import (
    FACTOR_MAX, FACTOR_MIN, MINIMO_REPOSICION_MAX, PRECIO_MAX, RECETA_CANTIDAD_MAX, validar_numero,
)

UNIDADES_BASE_VALIDAS = ("g", "ml", "pza")
UNIDADES_COMPRA_VALIDAS = ("kg", "L", "cja", "paq", "g", "ml", "pza")
# RF 2 / RF 4 CA2: el múltiplo físico de la unidad base siempre vale 1000 (1 kg = 1000 g, 1 L = 1000 ml).
# Recepción convierte kg/L con 1000 y el costo base se divide entre factor_conversion: si el
# catálogo guardara otro factor, la cantidad y el costo no cuadrarían.
FACTORES_FIJOS = {("g", "kg"): 1000, ("ml", "L"): 1000}


def _estado_pedido(datos) -> bool:
    """True = activar, False = desactivar; 400 si no es Activo/Inactivo."""
    valor = datos.estado.strip().lower()
    if valor not in ("activo", "inactivo"):
        raise DatosInvalidos("El estado debe ser Activo o Inactivo.")
    return valor == "activo"


def _lista(nombres) -> str:
    return ", ".join(nombres)


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


# =========================================================
# 1. CATÁLOGO MAESTRO DE INSUMOS (RF 2, RF 14, RNF 5)
#    Editar (PUT) no toca el estado. Desactivar/Activar: PATCH .../estado.
#    Eliminar (DELETE) solo si el insumo no tiene historial; si lo tiene -> 409.
#    Un insumo Inactivo no aparece en Recepción ni al armar recetas, pero sí
#    en reportes, lotes e historial.
# =========================================================
def normalizar_nombre(texto: Optional[str]) -> str:
    """Nombre como se guarda: sin espacios al inicio/fin y con los espacios internos colapsados."""
    return " ".join((texto or "").split())


def _clave_nombre(texto: Optional[str]) -> str:
    """Clave para comparar nombres sin distinguir mayúsculas, acentos en mayúscula ni espacios.
    Se compara en Python: LOWER() de SQLite no convierte letras acentuadas (É, Ñ)."""
    return normalizar_nombre(texto).casefold()


def _duplicado(db: Session, modelo, columna_id, nombre: str, excluir_id: Optional[int] = None):
    clave = _clave_nombre(nombre)
    for (id_fila, existente) in db.query(columna_id, modelo.nombre).all():
        if id_fila != excluir_id and _clave_nombre(existente) == clave:
            return existente
    return None


def _validar_numeros_insumo(datos) -> None:
    """Factor y mínimo dentro de lo que cabe en sus columnas (DECIMAL(10,4) y DECIMAL(10,2))."""
    validar_numero(datos.factor_conversion, "El factor de conversión", FACTOR_MAX, minimo=FACTOR_MIN)
    validar_numero(datos.minimo_reposicion, "El umbral mínimo", MINIMO_REPOSICION_MAX, minimo=0)


def _validar_unidad_compra(datos) -> None:
    """Unidad de compra del catálogo y, si es kg (base g) o L (base ml), factor exactamente 1000."""
    if datos.unidad_compra not in UNIDADES_COMPRA_VALIDAS:
        raise DatosInvalidos(f"Unidad de compra no válida. Usa {', '.join(UNIDADES_COMPRA_VALIDAS[:-1])} "
                             f"o {UNIDADES_COMPRA_VALIDAS[-1]}.")
    fijo = FACTORES_FIJOS.get((datos.unidad_medida, datos.unidad_compra))
    if fijo is not None and float(datos.factor_conversion) != fijo:
        raise DatosInvalidos(f"1 {datos.unidad_compra} = {fijo} {datos.unidad_medida}; el factor debe ser {fijo}.")


def _validar_numeros_producto(datos) -> None:
    validar_numero(datos.precio_venta, "El precio de venta", PRECIO_MAX, minimo=0.01, dinero=True)
    for r in datos.receta:
        validar_numero(r.cantidad_necesaria, "La cantidad de cada insumo en la receta", RECETA_CANTIDAD_MAX)


def es_activo(estado: Optional[str]) -> bool:
    return (estado or "Activo").strip().lower() == "activo"


def historial_insumo(db: Session, id_insumo: int) -> dict:
    """Registros que impiden borrar el insumo (recetas, lotes y movimientos)."""
    return {
        "recetas": db.query(Receta).filter(Receta.id_insumo == id_insumo).count(),
        "lotes": db.query(LoteInsumo).filter(LoteInsumo.id_insumo == id_insumo).count(),
        "movimientos": db.query(MovimientoInventario).filter(MovimientoInventario.id_insumo == id_insumo).count(),
        "mermas": db.query(Merma).filter(Merma.id_insumo == id_insumo).count(),
        "alertas": db.query(AlertaInventario).filter(AlertaInventario.id_insumo == id_insumo).count(),
    }


def describir_historial(h: dict) -> str:
    partes = []
    if h["recetas"]:
        partes.append(_plural(h["recetas"], "receta", "recetas"))
    if h["lotes"]:
        partes.append(_plural(h["lotes"], "lote", "lotes"))
    movimientos = h["movimientos"] + h["mermas"] + h["alertas"]
    if movimientos:
        partes.append(_plural(movimientos, "movimiento", "movimientos"))
    return ", ".join(partes)


def mensaje_productos_activos(productos: List[str]) -> str:
    """El insumo está en recetas de productos activos: no se puede eliminar ni desactivar."""
    return (f"Este insumo se usa en {_plural(len(productos), 'producto activo', 'productos activos')}: {_lista(productos)}. "
            "Primero desactiva esos productos o cambia sus recetas; mientras tanto no se puede eliminar ni desactivar.")


def mensaje_no_eliminar_insumo(h: dict, activo: bool, productos_activos: Optional[List[str]] = None) -> str:
    """RF 14: por qué no se puede eliminar y qué hacer en su lugar (lo muestra el diálogo Sí/No)."""
    if productos_activos:
        return mensaje_productos_activos(productos_activos)
    otros = dict(h, recetas=0)
    historial = describir_historial(otros)
    if h["recetas"]:
        texto = f"Este insumo se usa en {_plural(h['recetas'], 'receta', 'recetas')}"
        texto += f" y tiene historial ({historial})" if historial else ""
    else:
        texto = f"Este insumo tiene historial ({historial})"
    return texto + ("; puedes desactivarlo." if activo else "; ya está desactivado y conserva su historial.")


def productos_activos_con_insumo(db: Session, id_insumo: int) -> List[str]:
    filas = (
        db.query(Producto.nombre, Producto.estado)
        .join(Receta, Receta.id_producto == Producto.id_producto)
        .filter(Receta.id_insumo == id_insumo)
        .order_by(Producto.nombre.asc())
        .all()
    )
    return [nombre for nombre, estado in filas if es_activo(estado)]


def listar_insumos(db: Session, incluir_inactivos: bool = True):
    consulta = db.query(Insumo).order_by(Insumo.nombre.asc())
    if not incluir_inactivos:
        consulta = consulta.filter(Insumo.estado == "Activo")

    insumos = consulta.all()
    resultado = []
    for i in insumos:
        historial = historial_insumo(db, i.id_insumo)
        con_historial = any(historial.values())
        productos = productos_activos_con_insumo(db, i.id_insumo)
        resultado.append({
            "id_insumo": i.id_insumo,
            "nombre": i.nombre,
            "categoria": i.categoria,
            "unidad_medida": i.unidad_medida,
            "unidad_compra": i.unidad_compra or i.unidad_medida,
            "factor_conversion": float(i.factor_conversion or 1),
            "es_perecedero": bool(i.es_perecedero),
            "minimo_reposicion": float(i.minimo_reposicion),
            "estado": i.estado or "Activo",
            "en_uso": con_historial,
            "puede_eliminar": not con_historial,
            # Desactivar también está bloqueado mientras lo usen productos activos
            "puede_desactivar": es_activo(i.estado) and not productos,
            "motivo_no_eliminar": (
                (f"Se usa en productos activos ({_lista(productos)}): desactívalos o cambia sus recetas primero"
                 if productos else f"Tiene historial ({describir_historial(historial)}): usa Desactivar")
                if con_historial else ""
            ),
            "mensaje_no_eliminar": mensaje_no_eliminar_insumo(historial, es_activo(i.estado), productos) if con_historial else "",
            "usado_en_productos_activos": productos,
        })
    return {"insumos": resultado}


def crear_insumo(datos, db: Session, admin: Usuario):
    nombre = normalizar_nombre(datos.nombre)
    if not nombre:
        raise DatosInvalidos("El nombre del insumo es obligatorio.")
    if datos.unidad_medida not in UNIDADES_BASE_VALIDAS:
        raise DatosInvalidos("Unidad base no válida. Usa g, ml o pza.")
    if datos.factor_conversion <= 0:
        raise DatosInvalidos("El factor de conversión debe ser mayor a cero.")
    _validar_numeros_insumo(datos)
    _validar_unidad_compra(datos)

    duplicado = _duplicado(db, Insumo, Insumo.id_insumo, nombre)
    if duplicado:
        raise DatosInvalidos(f"Ya existe un insumo registrado con ese nombre («{duplicado}»).")

    nuevo = Insumo(
        nombre=nombre,
        categoria=datos.categoria.strip(),
        unidad_medida=datos.unidad_medida,
        unidad_compra=datos.unidad_compra,
        factor_conversion=datos.factor_conversion,
        es_perecedero=datos.es_perecedero,
        minimo_reposicion=datos.minimo_reposicion,
        estado="Activo",
    )
    db.add(nuevo)
    db.flush()

    registrar_bitacora(
        db, admin.id_usuario, "INSUMO_CREADO",
        f"Alta de insumo: {nuevo.nombre} ({nuevo.unidad_compra} -> {nuevo.factor_conversion:g} {nuevo.unidad_medida})",
    )
    db.commit()
    db.refresh(nuevo)
    return {"mensaje": "Insumo registrado correctamente.", "id_insumo": nuevo.id_insumo}


def actualizar_insumo(id_insumo: int, datos, db: Session, admin: Usuario):
    insumo = db.query(Insumo).filter(Insumo.id_insumo == id_insumo).first()
    if not insumo:
        raise NoEncontrado("Insumo no encontrado.")

    nombre = normalizar_nombre(datos.nombre)
    if not nombre:
        raise DatosInvalidos("El nombre del insumo es obligatorio.")
    if datos.unidad_medida not in UNIDADES_BASE_VALIDAS:
        raise DatosInvalidos("Unidad base no válida.")
    if datos.factor_conversion <= 0:
        raise DatosInvalidos("El factor de conversión debe ser mayor a cero.")
    _validar_numeros_insumo(datos)
    _validar_unidad_compra(datos)

    duplicado = _duplicado(db, Insumo, Insumo.id_insumo, nombre, excluir_id=id_insumo)
    if duplicado:
        raise DatosInvalidos(f"Otro insumo ya tiene ese nombre («{duplicado}»).")

    # La unidad base no cambia si ya hay lotes, recetas o movimientos: sus cantidades se
    # guardaron en la unidad anterior (500 g no son 500 ml) y quedarían mal interpretadas.
    if datos.unidad_medida != insumo.unidad_medida:
        historial = historial_insumo(db, id_insumo)
        if any(historial.values()):
            raise Conflicto(
                f"No se puede cambiar la unidad base de «{insumo.nombre}» de {insumo.unidad_medida} a {datos.unidad_medida}: "
                f"ya tiene historial en {insumo.unidad_medida} ({describir_historial(historial)}). "
                "Si necesitas otra unidad, crea un insumo nuevo con esa unidad y desactiva este."
            )

    insumo.nombre = nombre
    insumo.categoria = datos.categoria.strip()
    insumo.unidad_medida = datos.unidad_medida
    insumo.unidad_compra = datos.unidad_compra
    insumo.factor_conversion = datos.factor_conversion
    insumo.es_perecedero = datos.es_perecedero
    insumo.minimo_reposicion = datos.minimo_reposicion
    # El estado NO se cambia al editar (se usa PATCH /insumos/{id}/estado)

    registrar_bitacora(db, admin.id_usuario, "INSUMO_EDITADO", f"Actualización de insumo #{id_insumo}: {insumo.nombre}")
    db.commit()
    return {"mensaje": "Cambios guardados en el catálogo de insumos."}


def cambiar_estado_insumo(id_insumo: int, datos, db: Session, admin: Usuario):
    insumo = db.query(Insumo).filter(Insumo.id_insumo == id_insumo).first()
    if not insumo:
        raise NoEncontrado("Insumo no encontrado.")

    activar = _estado_pedido(datos)
    if activar == es_activo(insumo.estado):
        estado_txt = "activo" if activar else "inactivo"
        return {"mensaje": f"«{insumo.nombre}» ya estaba {estado_txt}.", "estado": insumo.estado}

    if not activar:
        productos = productos_activos_con_insumo(db, id_insumo)
        if productos:
            raise Conflicto(f"No se puede desactivar «{insumo.nombre}». Se usa en: {_lista(productos)}. "
                       "Desactiva o cambia esas recetas primero.")

    insumo.estado = "Activo" if activar else "Inactivo"
    if activar:
        registrar_bitacora(db, admin.id_usuario, "INSUMO_ACTIVADO", f"Insumo activado: {insumo.nombre}")
        mensaje = f"«{insumo.nombre}» está activo otra vez: ya aparece en Recepción y en las recetas."
    else:
        registrar_bitacora(db, admin.id_usuario, "INSUMO_DESACTIVADO", f"Insumo desactivado (conserva su historial): {insumo.nombre}")
        mensaje = f"«{insumo.nombre}» quedó inactivo: ya no aparece en Recepción ni en recetas nuevas; su historial se conserva."
    db.commit()
    return {"mensaje": mensaje, "estado": insumo.estado}


def eliminar_insumo(id_insumo: int, db: Session, admin: Usuario):
    insumo = db.query(Insumo).filter(Insumo.id_insumo == id_insumo).first()
    if not insumo:
        raise NoEncontrado("Insumo no encontrado.")

    historial = historial_insumo(db, id_insumo)
    productos = productos_activos_con_insumo(db, id_insumo)
    if productos:
        raise Conflicto(f"No se puede eliminar «{insumo.nombre}». {mensaje_productos_activos(productos)}")
    if any(historial.values()):
        raise Conflicto(f"No se puede eliminar «{insumo.nombre}» porque tiene historial ({describir_historial(historial)}). "
                   "Usa Desactivar para ocultarlo sin perder sus registros.")

    nombre = insumo.nombre
    db.delete(insumo)
    registrar_bitacora(db, admin.id_usuario, "INSUMO_ELIMINADO", f"Insumo eliminado del catálogo: {nombre}")
    db.commit()
    return {"mensaje": f"«{nombre}» se eliminó del catálogo."}


# =========================================================
# 2. PRODUCTOS Y RECETAS (RF 3, RF 14, RNF 5)
#    Mismo patrón que insumos: PUT no toca el estado, PATCH .../estado activa o
#    desactiva, DELETE solo si el producto nunca se vendió (si no -> 409).
#    Un producto activo no puede llevar insumos inactivos en su receta.
# =========================================================
def _ventas_producto(db: Session, id_producto: int) -> int:
    return db.query(DetalleVenta).filter(DetalleVenta.id_producto == id_producto).count()


def _validar_receta(db: Session, receta: list, permitidos_inactivos: set) -> None:
    """Insumos existentes y sin repetir. Un insumo inactivo solo se acepta si ya estaba
    en la receta (permitidos_inactivos) y el producto está inactivo."""
    insumos_ids = [r.id_insumo for r in receta]
    if len(insumos_ids) != len(set(insumos_ids)):
        raise DatosInvalidos("No repitas el mismo insumo en la receta.")
    inactivos = []
    for r in receta:
        ins = db.query(Insumo).filter(Insumo.id_insumo == r.id_insumo).first()
        if not ins:
            raise NoEncontrado(f"Insumo #{r.id_insumo} no encontrado.")
        if not es_activo(ins.estado) and r.id_insumo not in permitidos_inactivos:
            inactivos.append(ins.nombre)
    if inactivos:
        raise Conflicto(f"Estos insumos están inactivos y no se pueden usar en la receta: {_lista(inactivos)}. "
                   "Actívalos en Insumos o elige otros.")


def listar_productos_con_recetas(db: Session):
    productos = db.query(Producto).order_by(Producto.nombre.asc()).all()
    resultado = []

    for p in productos:
        renglones = db.query(Receta).filter(Receta.id_producto == p.id_producto).all()
        receta_det = []
        for r in renglones:
            ins = db.query(Insumo).filter(Insumo.id_insumo == r.id_insumo).first()
            receta_det.append({
                "id_receta": r.id_receta,
                "id_insumo": r.id_insumo,
                "insumo": ins.nombre if ins else f"Insumo #{r.id_insumo}",
                "unidad_medida": ins.unidad_medida if ins else "",
                "insumo_activo": bool(ins) and es_activo(ins.estado),
                "cantidad_necesaria": float(r.cantidad_necesaria),
            })

        ventas = _ventas_producto(db, p.id_producto)
        resultado.append({
            "id_producto": p.id_producto,
            "nombre": p.nombre,
            "categoria": p.categoria,
            "precio_venta": float(p.precio_venta),
            "estado": (p.estado or "activo").lower(),
            "total_insumos": len(receta_det),
            "receta": receta_det,
            "puede_eliminar": ventas == 0,
            "motivo_no_eliminar": (
                f"Tiene historial ({_plural(ventas, 'venta', 'ventas')}): usa Desactivar" if ventas else ""
            ),
            "mensaje_no_eliminar": (
                f"Este producto tiene historial ({_plural(ventas, 'venta', 'ventas')}); "
                + ("puedes desactivarlo para quitarlo de Caja." if es_activo(p.estado) else "ya está desactivado y conserva sus ventas.")
            ) if ventas else "",
        })

    return {"productos": resultado}


def crear_producto(datos, db: Session, admin: Usuario):
    nombre = normalizar_nombre(datos.nombre)
    if not nombre:
        raise DatosInvalidos("El nombre del producto es obligatorio.")
    duplicado = _duplicado(db, Producto, Producto.id_producto, nombre)
    if duplicado:
        raise DatosInvalidos(f"Ya existe un producto registrado con ese nombre («{duplicado}»).")
    _validar_numeros_producto(datos)
    _validar_receta(db, datos.receta, permitidos_inactivos=set())

    try:
        nuevo = Producto(
            nombre=nombre,
            categoria=datos.categoria.strip(),
            precio_venta=datos.precio_venta,
            estado="activo",
        )
        db.add(nuevo)
        db.flush()

        for r in datos.receta:
            db.add(Receta(
                id_producto=nuevo.id_producto,
                id_insumo=r.id_insumo,
                cantidad_necesaria=r.cantidad_necesaria,
            ))

        registrar_bitacora(
            db, admin.id_usuario, "PRODUCTO_CREADO",
            f"Alta de producto: {nuevo.nombre} (${float(nuevo.precio_venta):.2f}) con {len(datos.receta)} insumos",
        )
        db.commit()
        return {"mensaje": "Producto y receta registrados correctamente.", "id_producto": nuevo.id_producto}
    except Exception:
        db.rollback()
        raise


def actualizar_producto(id_producto: int, datos, db: Session, admin: Usuario):
    producto = db.query(Producto).filter(Producto.id_producto == id_producto).first()
    if not producto:
        raise NoEncontrado("Producto no encontrado.")

    nombre = normalizar_nombre(datos.nombre)
    if not nombre:
        raise DatosInvalidos("El nombre del producto es obligatorio.")
    duplicado = _duplicado(db, Producto, Producto.id_producto, nombre, excluir_id=id_producto)
    if duplicado:
        raise DatosInvalidos(f"Otro producto ya tiene ese nombre («{duplicado}»).")

    # Un producto inactivo puede conservar un insumo inactivo que ya tenía; uno activo, no.
    actuales = {r.id_insumo for r in db.query(Receta).filter(Receta.id_producto == id_producto).all()}
    _validar_numeros_producto(datos)
    _validar_receta(db, datos.receta, permitidos_inactivos=set() if es_activo(producto.estado) else actuales)

    try:
        # RF 3: Las ventas ya registradas conservan precio_unitario en detalle_venta y movimientos históricos
        producto.nombre = nombre
        producto.categoria = datos.categoria.strip()
        producto.precio_venta = datos.precio_venta
        # El estado NO se cambia al editar (se usa PATCH /productos/{id}/estado)

        db.query(Receta).filter(Receta.id_producto == id_producto).delete()
        for r in datos.receta:
            db.add(Receta(
                id_producto=id_producto,
                id_insumo=r.id_insumo,
                cantidad_necesaria=r.cantidad_necesaria,
            ))

        registrar_bitacora(db, admin.id_usuario, "PRODUCTO_EDITADO", f"Actualización de producto/receta #{id_producto}: {producto.nombre}")
        db.commit()
        return {"mensaje": "Producto y receta actualizados (aplica a ventas futuras)."}
    except Exception:
        db.rollback()
        raise


def cambiar_estado_producto(id_producto: int, datos, db: Session, admin: Usuario):
    producto = db.query(Producto).filter(Producto.id_producto == id_producto).first()
    if not producto:
        raise NoEncontrado("Producto no encontrado.")

    activar = _estado_pedido(datos)
    if activar == es_activo(producto.estado):
        estado_txt = "activo" if activar else "inactivo"
        return {"mensaje": f"«{producto.nombre}» ya estaba {estado_txt}.", "estado": (producto.estado or "activo").lower()}

    if activar:
        inactivos = [
            ins.nombre
            for ins in db.query(Insumo).join(Receta, Receta.id_insumo == Insumo.id_insumo)
                         .filter(Receta.id_producto == id_producto).order_by(Insumo.nombre.asc()).all()
            if not es_activo(ins.estado)
        ]
        if inactivos:
            raise Conflicto(f"No se puede activar «{producto.nombre}». Su receta usa insumos inactivos: {_lista(inactivos)}. "
                       "Actívalos en Insumos o cambia la receta primero.")

    producto.estado = "activo" if activar else "inactivo"
    if activar:
        registrar_bitacora(db, admin.id_usuario, "PRODUCTO_ACTIVADO", f"Producto activado: {producto.nombre}")
        mensaje = f"«{producto.nombre}» está activo otra vez: ya aparece en Caja."
    else:
        registrar_bitacora(db, admin.id_usuario, "PRODUCTO_DESACTIVADO", f"Producto desactivado (conserva sus ventas): {producto.nombre}")
        mensaje = f"«{producto.nombre}» quedó inactivo: ya no aparece en Caja; sus ventas se conservan."
    db.commit()
    return {"mensaje": mensaje, "estado": producto.estado}


def eliminar_producto(id_producto: int, db: Session, admin: Usuario):
    producto = db.query(Producto).filter(Producto.id_producto == id_producto).first()
    if not producto:
        raise NoEncontrado("Producto no encontrado.")

    ventas = _ventas_producto(db, id_producto)
    if ventas:
        raise Conflicto(f"No se puede eliminar «{producto.nombre}» porque tiene historial ({_plural(ventas, 'venta', 'ventas')}). "
                   "Usa Desactivar para quitarlo de Caja sin perder sus ventas.")

    nombre = producto.nombre
    db.query(Receta).filter(Receta.id_producto == id_producto).delete()
    db.delete(producto)
    registrar_bitacora(db, admin.id_usuario, "PRODUCTO_ELIMINADO", f"Producto eliminado del catálogo: {nombre}")
    db.commit()
    return {"mensaje": f"«{nombre}» se eliminó del catálogo."}

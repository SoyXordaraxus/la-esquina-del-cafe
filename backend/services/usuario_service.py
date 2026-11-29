"""
Servicio de usuarios (capa de Servicios, Diseño v2.1 Fig. 1): alta, edición, estado,
política de contraseñas (RF 1, RF 1.1, RF 14), inicio de sesión y recuperación con
código maestro (RF 1.2). Cada escritura va en una transacción con su bitácora.
"""
import hmac
import re
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Usuario
from services.bitacora import registrar_bitacora
from services.contrasenas import MENSAJE_POLITICA, cumple_politica, hashear, necesita_rehash, verificar
from services import intentos_login
from services.errores import Conflicto, DatosInvalidos, DemasiadosIntentos, ErrorNegocio, NoAutorizado, NoEncontrado
from services.secretos import codigo_maestro
from services.sesion import crear_token, invalidar_sesiones, rol_normalizado
from services.tiempo import NOMBRE_ZONA, formato_local

PATRON_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Código maestro del establecimiento para recuperar contraseñas sin correo: CODIGO_MAESTRO o,
# si no está definido, uno aleatorio generado en el primer arranque (services/secretos.py).
CODIGO_MAESTRO_RECUPERACION = codigo_maestro()


class CredencialesInvalidas(NoAutorizado):
    """Usuario o contraseña incorrectos (401: el login no tiene sesión que conservar)."""
    codigo = 401


# ---------------------------------------------------------------- reglas
def normalizar_correo(correo: Optional[str]) -> Optional[str]:
    """Correo opcional (CP-FUN-01): vacío -> None; si se captura, se valida el formato."""
    valor = (correo or "").strip().lower()
    if not valor:
        return None
    if not PATRON_CORREO.match(valor):
        raise DatosInvalidos("El correo electrónico no es válido. Ejemplo: nombre@dominio.com")
    return valor


def validar_politica(contrasena: str) -> None:
    """RF 1.1: solo letras y números, mínimo 8, con al menos una letra y un número."""
    if not cumple_politica(contrasena):
        raise DatosInvalidos(MENSAJE_POLITICA)


ROLES_VALIDOS = ("Administrador", "Cajero")


def _rol_valido(rol: Optional[str]) -> str:
    """Solo Administrador o Cajero (sin distinguir mayúsculas). Antes cualquier otro texto
    se convertía en Cajero sin avisar."""
    texto = (rol or "").strip().lower()
    for valido in ROLES_VALIDOS:
        if texto == valido.lower():
            return valido
    raise DatosInvalidos("El rol debe ser Administrador o Cajero.")


def _validar_nombre_y_correo(db: Session, nombre: str, correo: Optional[str], id_usuario: Optional[int] = None,
                             nombre_actual: Optional[str] = None) -> None:
    """
    El login acepta usuario O correo: un nombre de usuario no puede parecer un correo (con «@»)
    ni ser igual al correo de otra cuenta, y un correo no puede ser el nombre de usuario de otra.
    Una cuenta antigua que ya tenía «@» en el nombre puede conservarlo al editarse.
    """
    if "@" in nombre and nombre != nombre_actual:
        raise DatosInvalidos("El nombre de usuario no puede contener «@»: se confundiría con un correo al iniciar sesión.")
    otras = db.query(Usuario).filter(Usuario.id_usuario != id_usuario) if id_usuario else db.query(Usuario)
    if otras.filter(func.lower(Usuario.correo) == nombre.lower()).first():
        raise Conflicto(f"«{nombre}» es el correo de otra cuenta; elige otro nombre de usuario.")
    if correo and otras.filter(func.lower(Usuario.nombre_usuario) == correo.lower()).first():
        raise Conflicto(f"El correo {correo} es el nombre de usuario de otra cuenta.")


def _buscar_por_usuario_o_correo(db: Session, texto: str) -> Optional[Usuario]:
    return (
        db.query(Usuario)
        .filter((func.lower(Usuario.nombre_usuario) == texto.lower()) | (func.lower(Usuario.correo) == texto.lower()))
        .first()
    )


# ---------------------------------------------------------------- gestión (Administrador)
def listar_usuarios(db: Session) -> dict:
    usuarios = db.query(Usuario).order_by(Usuario.id_usuario.asc()).all()
    return {
        "usuarios": [
            {
                "id_usuario": u.id_usuario,
                "nombre_usuario": u.nombre_usuario,
                "correo": u.correo,
                "rol": rol_normalizado(u.rol),
                "estado": u.estado or "Activo",
                "fecha_registro": formato_local(u.fecha_registro, "%Y-%m-%d", "—"),
            }
            for u in usuarios
        ]
    }


def _es_admin_activo(usr: Usuario) -> bool:
    return rol_normalizado(usr.rol) == "Administrador" and (usr.estado or "").strip().lower() == "activo"


def _proteger_administradores(db: Session, id_admin: int, usr: Usuario, nuevo_rol: str, nuevo_estado: str) -> None:
    """
    RF 1: un Administrador no puede desactivarse ni quitarse el rol a sí mismo, y nunca
    puede quedar el sistema sin ningún Administrador activo (nadie podría gestionar usuarios).
    """
    deja_de_ser_admin_activo = _es_admin_activo(usr) and not (nuevo_rol == "Administrador" and nuevo_estado == "Activo")
    if usr.id_usuario == id_admin:
        if nuevo_estado != "Activo":
            raise DatosInvalidos("No puedes desactivar tu propia cuenta. Pide a otro Administrador que lo haga.")
        if nuevo_rol != "Administrador":
            raise DatosInvalidos("No puedes quitarte el rol de Administrador. Pide a otro Administrador que lo haga.")
    if deja_de_ser_admin_activo:
        otros = [u for u in db.query(Usuario).filter(Usuario.id_usuario != usr.id_usuario).all() if _es_admin_activo(u)]
        if not otros:
            raise DatosInvalidos(f"«{usr.nombre_usuario}» es el único Administrador activo: debe quedar al menos uno. "
                                 "Crea o activa otro Administrador antes de cambiar esta cuenta.")


def crear_usuario(db: Session, id_admin: int, nombre_usuario: str, correo: Optional[str], contrasena: str, rol: str) -> dict:
    try:
        nombre = (nombre_usuario or "").strip()
        if not nombre:
            raise DatosInvalidos("El nombre de usuario es obligatorio.")
        correo = normalizar_correo(correo)
        rol_valido = _rol_valido(rol)
        _validar_nombre_y_correo(db, nombre, correo)
        validar_politica(contrasena)

        if db.query(Usuario).filter(func.lower(Usuario.nombre_usuario) == nombre.lower()).first():
            raise Conflicto(f"El nombre de usuario «{nombre}» ya está en uso. Elige otro.")
        if correo and db.query(Usuario).filter(func.lower(Usuario.correo) == correo).first():
            raise Conflicto(f"El correo {correo} ya está registrado en otra cuenta.")

        nuevo = Usuario(nombre_usuario=nombre, correo=correo, contrasena=hashear(contrasena), rol=rol_valido, estado="Activo")
        db.add(nuevo)
        db.flush()
        registrar_bitacora(db, id_admin, "USUARIO_CREADO", f"Cuenta creada: {nuevo.nombre_usuario} ({rol_valido})")
        db.commit()
        return {"mensaje": "Usuario creado correctamente.", "id_usuario": nuevo.id_usuario}
    except Exception:
        db.rollback()
        raise


def editar_usuario(db: Session, id_admin: int, id_usuario: int, nombre_usuario: str, correo: Optional[str],
                   contrasena: Optional[str], rol: str, estado: str) -> dict:
    """Edita datos y estado (Activo/Inactivo). Contraseña vacía = conservar la actual."""
    try:
        usr = db.query(Usuario).filter(Usuario.id_usuario == id_usuario).first()
        if not usr:
            raise NoEncontrado("Usuario no encontrado.")
        nombre = (nombre_usuario or "").strip()
        if not nombre:
            raise DatosInvalidos("El nombre de usuario es obligatorio.")
        correo = normalizar_correo(correo)
        nuevo_rol = _rol_valido(rol)
        _validar_nombre_y_correo(db, nombre, correo, id_usuario=id_usuario, nombre_actual=usr.nombre_usuario)

        dup_user = (
            db.query(Usuario)
            .filter(func.lower(Usuario.nombre_usuario) == nombre.lower(), Usuario.id_usuario != id_usuario)
            .first()
        )
        if dup_user:
            raise Conflicto(f"El nombre de usuario «{nombre}» ya está en uso. Elige otro.")
        dup_mail = correo and (
            db.query(Usuario)
            .filter(func.lower(Usuario.correo) == correo, Usuario.id_usuario != id_usuario)
            .first()
        )
        if dup_mail:
            raise Conflicto(f"El correo {correo} ya está registrado en otra cuenta.")

        nuevo_estado = "Activo" if estado == "Activo" else "Inactivo"
        _proteger_administradores(db, id_admin, usr, nuevo_rol, nuevo_estado)

        if contrasena:   # vacía = conservar la actual; con espacios no cumple la política
            validar_politica(contrasena)
            usr.contrasena = hashear(contrasena)
            invalidar_sesiones(usr)   # las sesiones abiertas con la contraseña anterior se cierran

        estado_anterior = usr.estado
        usr.nombre_usuario = nombre
        usr.correo = correo
        usr.rol = nuevo_rol
        usr.estado = nuevo_estado

        accion = "USUARIO_DESACTIVADO" if (estado_anterior == "Activo" and usr.estado == "Inactivo") else "USUARIO_EDITADO"
        registrar_bitacora(db, id_admin, accion, f"Usuario #{id_usuario} ({usr.nombre_usuario}) · Rol: {usr.rol} · Estado: {usr.estado}")
        db.commit()
        return {"mensaje": "Datos del usuario actualizados."}
    except Exception:
        db.rollback()
        raise


# ---------------------------------------------------------------- sesión (RF 1, RF 1.2)
def iniciar_sesion(db: Session, usuario: str, contrasena: str) -> dict:
    user_input = (usuario or "").strip()
    pass_input = (contrasena or "").strip()
    # CP-INT-05: solo se exige que no estén vacíos. Una contraseña corta es una contraseña
    # incorrecta más (mismo mensaje y mismo conteo de intentos): el login no revela la regla.
    if not user_input or not pass_input:
        raise DatosInvalidos("Escribe tu usuario y tu contraseña.")

    encontrado = _buscar_por_usuario_o_correo(db, user_input)
    # El límite cuenta por cuenta (su nombre y su correo comparten conteo) o por texto si no existe
    clave = f"id:{encontrado.id_usuario}" if encontrado else f"txt:{user_input.lower()}"
    if intentos_login.esta_bloqueado(clave):
        raise DemasiadosIntentos(intentos_login.MENSAJE_BLOQUEO)
    if not encontrado or not verificar(pass_input, encontrado.contrasena):
        cuenta = f"'{encontrado.nombre_usuario}'" if encontrado else f"inexistente '{user_input[:60]}'"
        fallos = intentos_login.registrar_fallo(clave)
        _registrar_intento_fallido(db, encontrado, "SESION_FALLIDA",
                                   f"Inicio de sesión fallido (usuario o contraseña incorrectos) para la cuenta {cuenta} "
                                   f"(intento {fallos} de {intentos_login.MAX_INTENTOS} en 15 min)")
        if fallos >= intentos_login.MAX_INTENTOS:
            _registrar_intento_fallido(db, encontrado, "SESION_BLOQUEADA",
                                       f"Inicio de sesión bloqueado 15 min para la cuenta {cuenta} "
                                       f"por {fallos} intentos fallidos")
        raise CredencialesInvalidas("Usuario o contraseña incorrectos.")
    if (encontrado.estado or "").lower() != "activo":
        raise NoAutorizado("Esta cuenta está desactivada. Contacta al Administrador.")
    intentos_login.limpiar(clave)

    rol_norm = rol_normalizado(encontrado.rol)   # contrato del frontend: "Administrador" | "Cajero"
    # Migra contraseñas antiguas en texto plano (o con menos iteraciones) al hash actual
    if necesita_rehash(encontrado.contrasena):
        encontrado.contrasena = hashear(pass_input)
    registrar_bitacora(db, encontrado.id_usuario, "SESION_INICIADA", f"Inicio de sesión correcto · Rol: {rol_norm}")
    db.commit()
    return {
        "id_usuario": encontrado.id_usuario,
        "nombre_usuario": encontrado.nombre_usuario,
        "nombre": encontrado.nombre_usuario,   # lo usa menu.js para el avatar
        "correo": encontrado.correo,
        "rol": rol_norm,
        "token": crear_token(encontrado),
        "zona_horaria": NOMBRE_ZONA,           # config.js la usa para mostrar fechas
    }


def _id_para_bitacora(db: Session, encontrado: Optional[Usuario]) -> Optional[int]:
    """
    La bitácora exige un usuario: el intento se anota en la cuenta afectada; si el dato no
    corresponde a ninguna cuenta, en el primer Administrador (el detalle lo aclara).
    """
    if encontrado is not None:
        return encontrado.id_usuario
    admin = (db.query(Usuario).filter(func.lower(Usuario.rol).like("%admin%"))
             .order_by(Usuario.id_usuario.asc()).first())
    return admin.id_usuario if admin else None


def _registrar_intento_fallido(db: Session, encontrado: Optional[Usuario], accion: str, detalle: str) -> None:
    """Bitácora de un intento rechazado; se guarda aunque la operación falle. Nunca falla."""
    try:
        db.rollback()
        id_usuario = _id_para_bitacora(db, encontrado)
        if id_usuario is not None:
            registrar_bitacora(db, id_usuario, accion, detalle)
            db.commit()
    except Exception:
        db.rollback()


def cerrar_sesion(db: Session, usuario: Usuario) -> dict:
    """POST /api/auth/logout: el token actual (y cualquier otro de este usuario) deja de valer."""
    try:
        invalidar_sesiones(usuario)
        registrar_bitacora(db, usuario.id_usuario, "SESION_CERRADA", "Cierre de sesión")
        db.commit()
        return {"mensaje": "Sesión cerrada."}
    except Exception:
        db.rollback()
        raise


def recuperar_contrasena(db: Session, usuario: str, codigo_maestro: str, nueva_contrasena: str) -> dict:
    """
    El 403 por código incorrecto no es "sesión vencida" (config.js solo cierra sesión con 401).
    Cada intento queda en la bitácora: RECUPERACION_CONTRASENA si se cambió y
    RECUPERACION_FALLIDA con el motivo si no (nunca se anota el código ni la contraseña).
    Límite: 5 fallos por cuenta en 15 min -> 429 y RECUPERACION_BLOQUEADA (conteo "rec:",
    independiente del de inicio de sesión).
    """
    user_input = (usuario or "").strip()
    encontrado = _buscar_por_usuario_o_correo(db, user_input) if user_input else None
    cuenta = f"'{encontrado.nombre_usuario}'" if encontrado else f"inexistente '{user_input[:60]}'"
    # Mismo límite que el login (5 fallos en 15 min) con un conteo aparte: "rec:" no se mezcla con "id:"/"txt:"
    clave = f"rec:id:{encontrado.id_usuario}" if encontrado else f"rec:txt:{user_input.lower()}"
    if intentos_login.esta_bloqueado(clave):
        raise DemasiadosIntentos(intentos_login.MENSAJE_BLOQUEO)
    try:
        codigo = (codigo_maestro or "").strip().encode("utf-8")
        if not hmac.compare_digest(codigo, CODIGO_MAESTRO_RECUPERACION.encode("utf-8")):
            raise NoAutorizado("El Código Maestro de recuperación es incorrecto.")

        nueva_pass = nueva_contrasena or ""   # sin strip: los espacios no cumplen la política (RF 1.1)
        if not user_input:
            raise DatosInvalidos("Escribe tu usuario o correo.")
        validar_politica(nueva_pass)

        if not encontrado:
            raise NoEncontrado("No se encontró ningún usuario o correo registrado con ese dato.")
        if (encontrado.estado or "").lower() != "activo":
            raise NoAutorizado("Esta cuenta está desactivada. Contacta al Administrador.")
    except ErrorNegocio as error:
        fallos = intentos_login.registrar_fallo(clave)
        _registrar_intento_fallido(db, encontrado, "RECUPERACION_FALLIDA",
                                   f"Intento de recuperación de contraseña rechazado para la cuenta {cuenta} "
                                   f"(intento {fallos} de {intentos_login.MAX_INTENTOS}): {error.mensaje}")
        if fallos >= intentos_login.MAX_INTENTOS:
            _registrar_intento_fallido(db, encontrado, "RECUPERACION_BLOQUEADA",
                                       f"Recuperación de contraseña bloqueada 15 min para la cuenta {cuenta} "
                                       f"por {fallos} intentos fallidos")
        raise

    encontrado.contrasena = hashear(nueva_pass)
    invalidar_sesiones(encontrado)   # quien tuviera una sesión abierta con la contraseña anterior la pierde
    intentos_login.limpiar(f"id:{encontrado.id_usuario}")   # con la contraseña nueva ya puede entrar
    intentos_login.limpiar(clave)
    registrar_bitacora(db, encontrado.id_usuario, "RECUPERACION_CONTRASENA",
                       f"Restablecimiento local de contraseña mediante Código Maestro para '{encontrado.nombre_usuario}'.")
    db.commit()
    return {"mensaje": f"Contraseña actualizada correctamente para {encontrado.nombre_usuario}. Ya puedes iniciar sesión."}

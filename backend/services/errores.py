"""
Errores de negocio de la capa de Servicios (Diseño v2.1, Fig. 1).

Los servicios no conocen HTTP: lanzan estas excepciones con un mensaje en lenguaje
de negocio (RNF 4) y main.py las convierte en la respuesta {"detail": mensaje} con
el código que corresponde. Así los controladores (routes/) solo validan la entrada,
aplican el rol y llaman al servicio.
"""


class ErrorNegocio(Exception):
    codigo = 400

    def __init__(self, mensaje: str):
        super().__init__(mensaje)
        self.mensaje = mensaje


class DatosInvalidos(ErrorNegocio):
    codigo = 400


class NoAutorizado(ErrorNegocio):
    codigo = 403


class NoEncontrado(ErrorNegocio):
    codigo = 404


class Conflicto(ErrorNegocio):
    codigo = 409


class DemasiadosIntentos(ErrorNegocio):
    codigo = 429


class ErrorInterno(ErrorNegocio):
    codigo = 500

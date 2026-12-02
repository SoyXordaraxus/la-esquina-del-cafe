import logging
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DataError

from database import SessionLocal, engine
from migraciones import aplicar_migraciones
from services.errores import ErrorNegocio
from routes import (
    auth, bitacora, caducidades, catalogos, inventario, mermas, panel, recepcion, reportes, respaldos as rutas_respaldos,
    usuarios, ventas,
)
from services import respaldos, revision_caducidades

logging.basicConfig(level=logging.WARNING, format="%(levelname)s:     %(name)s - %(message)s")
logging.getLogger("esquina").setLevel(logging.INFO)
logger = logging.getLogger("esquina")

app = FastAPI(title="La Esquina del Café - API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Capa de Servicios -> HTTP: los errores de negocio llegan con su mensaje y su código
@app.exception_handler(ErrorNegocio)
async def error_de_negocio(_request: Request, error: ErrorNegocio):
    return JSONResponse(status_code=error.codigo, content={"detail": error.mensaje})


# Red de seguridad (services/limites.py valida antes): si aun así un número no cabe en su
# columna (MySQL estricto: "Out of range value"), respuesta legible y nunca un 500.
@app.exception_handler(DataError)
async def valor_fuera_de_rango(_request: Request, error: DataError):
    logger.warning("Valor rechazado por la base de datos: %s", error.orig)
    return JSONResponse(status_code=400, content={
        "detail": "Uno de los valores capturados es demasiado grande o no tiene un formato válido. Revisa las cantidades y montos."})


# Caché del navegador:
#  - .html: no-store (ni en el bfcache): tras cerrar sesión, "Atrás" debe pedirlas de nuevo
#    y menu.js redirige a login.html.
#  - .js y .css: no-cache = el navegador puede guardarlos pero los REVALIDA en cada carga
#    (StaticFiles manda ETag/Last-Modified: si no cambiaron responde 304 sin cuerpo). Así,
#    al actualizar el sistema nadie se queda con un usuarios.js o estilos.css viejo.
#  - Imágenes y demás: el comportamiento por omisión.
@app.middleware("http")
async def control_de_cache(request: Request, call_next):
    respuesta = await call_next(request)
    ruta = request.url.path
    if ruta.endswith(".html") or ruta.endswith("/"):
        respuesta.headers["Cache-Control"] = "no-store"
    elif ruta.endswith(".js") or ruta.endswith(".css"):
        respuesta.headers["Cache-Control"] = "no-cache"
    return respuesta


app.include_router(auth.router)
app.include_router(panel.router)
app.include_router(inventario.router)
app.include_router(ventas.router)
app.include_router(recepcion.router)
app.include_router(caducidades.router)
app.include_router(mermas.router)
app.include_router(catalogos.router)
app.include_router(usuarios.router)
app.include_router(reportes.router)
app.include_router(bitacora.router)
app.include_router(rutas_respaldos.router)


# Migraciones ligeras (migraciones.py): agrega a una base ya existente las columnas,
# índices y triggers que create_all no agrega. Va antes del respaldo diario.
@app.on_event("startup")
def migrar_base():
    try:
        aplicar_migraciones(engine)
    except Exception:
        logger.exception("No se pudieron aplicar las migraciones de la base de datos")


# RF 6: revisión de caducidades al arrancar (después de las migraciones) y una vez por día
# del negocio (hilo daemon). Un lote pasa a Caducado cuando la fecha actual es posterior a
# su caducidad; si caduca hoy sigue Vigente todo el día.
@app.on_event("startup")
def revisar_caducidades_al_iniciar():
    try:
        revision_caducidades.revisar_caducidades()
        revision_caducidades.iniciar_programador()
    except Exception:
        logger.exception("No se pudo iniciar la revisión de caducidades")


# RF 21: respaldo diario programado (hilo daemon). La primera revisión es inmediata:
# si ya pasó HORA_RESPALDO y no hay respaldo diario de hoy, se genera al arrancar.
@app.on_event("startup")
def iniciar_respaldo_diario():
    try:
        respaldos.iniciar_programador()
    except Exception:
        logger.exception("No se pudo iniciar el respaldo diario programado")


# RF 21: Respaldo automático al cerrarse el servidor
@app.on_event("shutdown")
def respaldo_al_cerrar():
    revision_caducidades.detener_programador()
    respaldos.detener_programador()
    db = SessionLocal()
    try:
        admin = respaldos.primer_admin(db)
        if admin is None:
            logger.warning("Respaldo al cerrar omitido: no existe ningún usuario Administrador.")
            return
        resultado = respaldos.generar_respaldo(db, tipo="auto_cierre", id_usuario=admin.id_usuario)
        logger.info("Respaldo al cerrar: %s", resultado["archivo"])
    except Exception:
        logger.exception("No se pudo generar el respaldo automático al cerrar el servidor")
    finally:
        db.close()


@app.get("/", include_in_schema=False)
def raiz():
    return RedirectResponse(url="/login.html")


# Marca para config.js: si este archivo existe, la página la sirvió FastAPI y el API está en
# el mismo origen (sin importar PUERTO). Con file:// o un servidor estático externo no existe
# y config.js usa PUERTO_API. Va antes del mount del frontend para que no lo tape.
@app.get("/servidor-api.js", include_in_schema=False)
def marca_servidor_api():
    return Response("window.SERVIDO_POR_FASTAPI = true;\n", media_type="application/javascript",
                    headers={"Cache-Control": "no-cache"})


# Servir frontend estático desde http://127.0.0.1:8000/login.html (Fig. 6).
# Se monta al final: un mount en "/" captura todo lo que no haya atendido un router antes.
ruta_frontend = Path(__file__).resolve().parent.parent / "frontend"
if ruta_frontend.exists():
    app.mount("/", StaticFiles(directory=str(ruta_frontend), html=True), name="frontend")
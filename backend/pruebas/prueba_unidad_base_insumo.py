"""
Prueba: no cambiar la unidad base de un insumo con historial (bug exploratorio 7).

Si un insumo ya tiene lotes, recetas o movimientos, sus cantidades están guardadas en la
unidad base actual: cambiarla (g -> ml) las reinterpretaría mal. Ahora:
  - PUT con otra unidad_medida -> 409 con mensaje que sugiere crear un insumo nuevo;
  - el resto de los datos sí se puede editar; un insumo sin historial sí cambia de unidad;
  - insumos.js deshabilita el selector de unidad base al editar un insumo en uso.

Uso (desde backend/):  python3 pruebas/prueba_unidad_base_insumo.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_unidad_base.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Insumo  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
API = "/api/catalogos/insumos"
CAMPOS = ("nombre", "categoria", "unidad_medida", "unidad_compra", "factor_conversion", "es_perecedero", "minimo_reposicion")


def insumos():
    return {i["nombre"]: i for i in c.get(API, headers=A).json()["insumos"]}


def put(ins, **cambios):
    return c.put(f"{API}/{ins['id_insumo']}", headers=A, json={**{k: ins[k] for k in CAMPOS}, **cambios})


def unidad_bd(id_insumo):
    with SessionLocal() as db:
        return db.get(Insumo, id_insumo).unidad_medida


ins = insumos()
LECHE, ARROZ = ins["Leche entera"], ins["Arroz a granel"]

print("== Con historial: la unidad base no cambia")
r = put(LECHE, unidad_medida="g", unidad_compra="kg")
det = r.json().get("detail", "")
ok(r.status_code == 409 and "No se puede cambiar la unidad base de «Leche entera» de ml a g" in det and "crea un insumo nuevo" in det,
   f"Leche (recetas, lotes, movimientos) ml -> g: 409 «{det}»")
ok(unidad_bd(LECHE["id_insumo"]) == "ml", "Leche sigue en ml")
r = put(ARROZ, unidad_medida="pza", unidad_compra="pza", factor_conversion=1)
ok(r.status_code == 409 and "lote" in r.json()["detail"], f"Arroz (solo lotes) g -> pza: 409 «{r.json().get('detail')}»")
r = put(LECHE, minimo_reposicion=4000, categoria="Lácteos frescos")
ok(r.status_code == 200 and insumos()["Leche entera"]["minimo_reposicion"] == 4000, "sí se pueden editar los demás datos (mínimo, categoría)")

print("== Solo con recetas también")
r = c.post(API, headers=A, json={"nombre": "Canela molida", "categoria": "Especias", "unidad_medida": "g", "unidad_compra": "kg",
                                 "factor_conversion": 1000, "es_perecedero": False, "minimo_reposicion": 50})
CANELA = insumos()["Canela molida"]
r = put(CANELA, unidad_medida="pza", unidad_compra="pza", factor_conversion=1)
ok(r.status_code == 200 and unidad_bd(CANELA["id_insumo"]) == "pza", "sin historial: g -> pza se permite")
r = put(insumos()["Canela molida"], unidad_medida="g", unidad_compra="kg", factor_conversion=1000)
ok(r.status_code == 200, "y se puede regresar a g")
r = c.post("/api/catalogos/productos", headers=A, json={"nombre": "Café con canela", "categoria": "Bebidas calientes", "precio_venta": 40,
                                                        "receta": [{"id_insumo": CANELA["id_insumo"], "cantidad_necesaria": 2}]})
ok(r.status_code == 201, "producto con receta que usa la canela")
r = put(insumos()["Canela molida"], unidad_medida="ml", unidad_compra="L")
ok(r.status_code == 409 and "1 receta" in r.json()["detail"], f"con 1 receta: 409 «{r.json().get('detail')}»")

print("== insumos.js: selector de unidad base deshabilitado si el insumo está en uso")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argInsumos, raiz] = process.argv.slice(-2);
const elementos = {};
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: "", style: {}, className: "", disabled: false,
  addEventListener() {}, reset() {} };
const ctx = { console, setTimeout() {}, URLSearchParams, window: { location: { search: "" } },
  document: { addEventListener() {}, getElementById: el },
  fetch: async () => ({ ok: true, status: 200, json: async () => JSON.parse(argInsumos) }),
  API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
  abrirModal() {}, cerrarModal() {}, mostrarConfirmacion() {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/insumos.js", "utf8"), ctx);
(async () => {
  await vm.runInContext("cargarInsumos()", ctx);
  const lista = JSON.parse(argInsumos).insumos, id = n => lista.find(i => i.nombre === n).id_insumo;
  const estado = () => ({ disabled: el("insumo-u-base").disabled, ayuda: el("insumo-u-base-ayuda").style.display, valor: el("insumo-u-base").value });
  const res = {};
  vm.runInContext(`abrirModalEditar(${id("Leche entera")})`, ctx); res.leche = estado();
  vm.runInContext(`abrirModalEditar(${id("Sin uso")})`, ctx); res.sinUso = estado();
  vm.runInContext(`abrirModalEditar(${id("Leche entera")})`, ctx);
  vm.runInContext(`abrirModalNuevo()`, ctx); res.nuevo = estado();
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de insumos.js)")
else:
    datos = c.get(API, headers=A).json()
    datos["insumos"].append(dict(datos["insumos"][0], id_insumo=999, nombre="Sin uso", en_uso=False, unidad_medida="pza"))
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(datos), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["leche"] == {"disabled": True, "ayuda": "block", "valor": "ml"}, f"Leche (en uso): deshabilitado con ayuda, conserva ml {res['leche']}")
        ok(not res["sinUso"]["disabled"] and res["sinUso"]["ayuda"] == "none", "insumo sin historial: habilitado")
        ok(not res["nuevo"]["disabled"] and res["nuevo"]["ayuda"] == "none", "Nuevo insumo (tras editar uno en uso): habilitado otra vez")
html = (RAIZ / "frontend" / "insumos.html").read_text(encoding="utf-8")
ok("Para otra unidad, crea un insumo nuevo." in html, "insumos.html explica por qué está fija y sugiere crear un insumo nuevo")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

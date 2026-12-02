"""
Prueba: RF 4 CA2 / RF 2 (SRS v1.2) — conversión con el factor del catálogo.

"El sistema convierte la cantidad a unidad base (cantidad × factor de conversión)."
Antes, recepción usaba 1000 para kg/L aunque el catálogo dijera otro factor, mientras el
costo base se dividía entre factor_conversion: cantidad y costo no cuadraban.
Solución: kg ↔ g y L ↔ ml SIEMPRE valen 1000.

  - Alta y edición de insumos: (g, kg) y (ml, L) exigen factor exactamente 1000 (400 con
    "1 kg = 1000 g; el factor debe ser 1000"); otras combinaciones siguen libres.
  - La edición valida también la unidad de compra (antes aceptaba "bulto").
  - Recepción: 2 kg = 2000 g y el costo por g = costo ÷ 1000 (cuadran).
  - Datos iniciales (seed): ningún insumo kg/L con factor distinto de 1000.
  - insumos.js: con kg/g o L/ml el factor queda en 1000 y de solo lectura, la vista previa
    coincide con lo que se guarda; en otros casos el factor es editable.

Uso (desde backend/):  python3 pruebas/prueba_factor_conversion.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_factor_conversion.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Insumo, LoteInsumo  # noqa: E402
from services.inventario_service import costo_por_unidad_base  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
API = "/api/catalogos/insumos"
CAMPOS = ("nombre", "categoria", "unidad_medida", "unidad_compra", "factor_conversion", "es_perecedero", "minimo_reposicion")
BASE = {"categoria": "Varios", "es_perecedero": False, "minimo_reposicion": 10}


def insumos():
    return {i["nombre"]: i for i in c.get(API, headers=A).json()["insumos"]}


def alta(nombre, base, compra, factor):
    return c.post(API, headers=A, json={**BASE, "nombre": nombre, "unidad_medida": base, "unidad_compra": compra,
                                       "factor_conversion": factor})


def put(ins, **cambios):
    return c.put(f"{API}/{ins['id_insumo']}", headers=A, json={**{k: ins[k] for k in CAMPOS}, **cambios})


print("== Datos iniciales (seed)")
with SessionLocal() as db:
    malos = db.execute(text(
        "SELECT nombre, unidad_medida, unidad_compra, factor_conversion FROM insumo "
        "WHERE ((unidad_medida = 'g' AND unidad_compra = 'kg') OR (unidad_medida = 'ml' AND unidad_compra = 'L')) "
        "AND factor_conversion <> 1000")).all()
    total = db.execute(text("SELECT COUNT(*) FROM insumo WHERE (unidad_medida = 'g' AND unidad_compra = 'kg') "
                            "OR (unidad_medida = 'ml' AND unidad_compra = 'L')")).scalar()
ok(total > 0 and not malos, f"{total} insumos kg/L en el seed, ninguno con factor distinto de 1000: {malos}")

print("== Alta de insumos")
for base, compra, factor in (("g", "kg", 500), ("g", "kg", 1), ("ml", "L", 999), ("ml", "L", 1000.5)):
    r = alta(f"Prueba {base}-{compra}-{factor}", base, compra, factor)
    ok(r.status_code == 400 and r.json()["detail"] == f"1 {compra} = 1000 {base}; el factor debe ser 1000.",
       f"{base}/{compra} con factor {factor} -> 400 «{r.json().get('detail')}»")
r = alta("Azúcar mascabado", "g", "kg", 1000)
ok(r.status_code == 201, f"g/kg con factor 1000 -> 201 ({r.status_code})")
r = alta("Crema para batir", "ml", "L", 1000)
ok(r.status_code == 201, f"ml/L con factor 1000 -> 201 ({r.status_code})")
r = alta("Galletas surtidas", "pza", "cja", 24)
ok(r.status_code == 201, "pza/cja con factor libre (24) -> 201")
r = alta("Café en grano (bolsa 250 g)", "g", "paq", 250)
ok(r.status_code == 201, "g/paq con factor libre (250) -> 201")
r = alta("Insumo bulto", "g", "bulto", 25000)
ok(r.status_code == 400 and "Unidad de compra no válida" in r.json()["detail"], f"alta con 'bulto' -> 400 «{r.json().get('detail')}»")

print("== Edición de insumos")
ins = insumos()
r = put(ins["Azúcar mascabado"], factor_conversion=900)
ok(r.status_code == 400 and r.json()["detail"] == "1 kg = 1000 g; el factor debe ser 1000.",
   f"editar g/kg a factor 900 -> 400 «{r.json().get('detail')}»")
r = put(ins["Crema para batir"], factor_conversion=1)
ok(r.status_code == 400 and "1 L = 1000 ml" in r.json()["detail"], "editar ml/L a factor 1 -> 400")
r = put(ins["Azúcar mascabado"], unidad_compra="bulto", factor_conversion=25000)
ok(r.status_code == 400 and "Unidad de compra no válida" in r.json()["detail"],
   f"editar con unidad de compra 'bulto' -> 400 «{r.json().get('detail')}»")
with SessionLocal() as db:
    az = db.get(Insumo, ins["Azúcar mascabado"]["id_insumo"])
    ok(az.unidad_compra == "kg" and float(az.factor_conversion) == 1000, "los intentos rechazados no cambiaron el insumo")
r = put(ins["Azúcar mascabado"], unidad_compra="paq", factor_conversion=500)
ok(r.status_code == 200, "editar a g/paq con factor 500 -> 200 (combinación libre)")
r = put(insumos()["Azúcar mascabado"], unidad_compra="kg", factor_conversion=1000)
ok(r.status_code == 200, "volver a g/kg con factor 1000 -> 200")

print("== Recepción: cantidad y costo cuadran")
r = c.post("/api/almacen/recepcion", headers=A, json={"id_insumo": ins["Azúcar mascabado"]["id_insumo"], "codigo_lote": "AZ-021226",
                                                    "cantidad_ingresada": 2, "unidad_compra": "kg", "costo_unitario": 50})
ok(r.status_code == 201 and r.json()["cantidad_guardada"] == 2000, f"2 kg -> 2000 g ({r.json().get('cantidad_guardada')})")
with SessionLocal() as db:
    lote = db.query(LoteInsumo).filter(LoteInsumo.codigo_lote == "AZ-021226").first()
    insumo = db.get(Insumo, lote.id_insumo)
    costo_g = costo_por_unidad_base(lote, insumo)
    ok(abs(costo_g - 0.05) < 1e-9, f"costo por g = $50 ÷ 1000 = $0.05 ({costo_g})")
    ok(abs(costo_g * float(lote.cantidad_recibida) - 100.0) < 1e-6, "2000 g × $0.05 = $100 = 2 kg × $50 (cuadran)")

print("== insumos.js: factor fijo de solo lectura")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argInsumos, raiz] = process.argv.slice(-2);
const elementos = {}, handlers = {};
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: "", style: {}, className: "",
  disabled: false, readOnly: false, addEventListener(t, f) { handlers[id + ":" + t] = f; }, reset() {} };
let alCargar = null;
const ctx = { console, setTimeout() {}, setInterval() {}, URLSearchParams, window: { location: { search: "" } },
  document: { addEventListener(t, f) { if (t === "DOMContentLoaded") alCargar = f; }, getElementById: el },
  fetch: async () => ({ ok: true, status: 200, json: async () => JSON.parse(argInsumos) }),
  API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
  abrirModal() {}, cerrarModal() {}, mostrarConfirmacion() {}, obtenerUsuario: () => ({ rol: "Administrador" }) };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/insumos.js", "utf8"), ctx);
(async () => {
  await vm.runInContext("cargarInsumos()", ctx);
  await alCargar();
  const lista = JSON.parse(argInsumos).insumos, id = n => lista.find(i => i.nombre === n).id_insumo;
  const estado = () => ({ valor: Number(el("insumo-factor").value), soloLectura: el("insumo-factor").readOnly,
    ayuda: el("insumo-factor-ayuda").style.display, vista: el("preview-conversion").innerHTML });
  const cambiar = (base, compra) => { el("insumo-u-base").value = base; el("insumo-u-compra").value = compra;
    handlers["insumo-u-compra:change"](); return estado(); };
  const res = {};
  vm.runInContext("abrirModalNuevo()", ctx); res.nuevo = estado();
  res.cja = cambiar("pza", "cja");
  el("insumo-factor").value = 30; handlers["insumo-factor:input"](); res.cja30 = estado();
  res.L = cambiar("ml", "L");
  res.paq = cambiar("g", "paq");
  res.gg = cambiar("g", "g");
  vm.runInContext(`abrirModalEditar(${id("Factor viejo")})`, ctx); res.viejo = estado();
  vm.runInContext(`abrirModalEditar(${id("Huevo")})`, ctx); res.huevo = estado();
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de insumos.js)")
else:
    datos = c.get(API, headers=A).json()
    # Un insumo guardado antes de esta regla con kg y factor 900: el formulario lo corrige a 1000
    datos["insumos"].append(dict(insumos()["Azúcar mascabado"], id_insumo=999, nombre="Factor viejo", factor_conversion=900))
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(datos), str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        n = res["nuevo"]
        ok(n["valor"] == 1000 and n["soloLectura"] and n["ayuda"] == "block", f"Nuevo (g/kg): factor 1000 de solo lectura con ayuda {n}")
        ok("1 kg = 1000 g" in n["vista"], "vista previa «1 kg = 1000 g»")
        ok(not res["cja"]["soloLectura"] and res["cja"]["ayuda"] == "none", "pza/cja: factor editable")
        ok(res["cja30"]["valor"] == 30 and "1 cja = 30 pza" in res["cja30"]["vista"], "pza/cja: la vista previa sigue al factor capturado")
        ok(res["L"]["valor"] == 1000 and res["L"]["soloLectura"] and "1 L = 1000 ml" in res["L"]["vista"],
           "ml/L: factor 1000 de solo lectura y vista previa «1 L = 1000 ml»")
        ok(not res["paq"]["soloLectura"], "g/paq: factor editable")
        ok(not res["gg"]["soloLectura"] and res["gg"]["valor"] == 1, "g/g: factor 1 editable")
        ok(res["viejo"]["valor"] == 1000 and res["viejo"]["soloLectura"] and "1 kg = 1000 g" in res["viejo"]["vista"],
           f"editar un kg guardado con factor 900: el formulario muestra y guardará 1000 {res['viejo']}")
        ok(res["huevo"]["valor"] == 30 and not res["huevo"]["soloLectura"], "Huevo (pza/cja 30): conserva su factor y es editable")
html = (RAIZ / "frontend" / "insumos.html").read_text(encoding="utf-8")
ok('id="insumo-factor-ayuda"' in html, "insumos.html tiene la ayuda del factor fijo")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

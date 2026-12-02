"""
Prueba de las unidades de Recepción (bug exploratorio 2).

  - convertir_a_unidad_base ya no devuelve la cantidad sin convertir: solo acepta la unidad
    base, su múltiplo (kg <-> g, L <-> ml) o la unidad de compra del catálogo (cja, paq...)
    con su factor. Cualquier otra -> 400 con la lista de unidades válidas.
  - 2 cja de "Vasos 12 oz" (factor 50) = 100 pza; leche con kg -> 400.
  - El catálogo de recepción trae las unidades válidas de cada insumo y recepcion.js llena el
    selector SOLO con ellas (incluida la unidad de compra con su factor).

Uso (desde backend/):  python3 pruebas/prueba_unidades_recepcion.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_unidades_recepcion.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Insumo, LoteInsumo  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
CAD = str(hoy_local() + timedelta(days=30))
_n = iter(range(7000, 8000))

r = c.post("/api/catalogos/insumos", headers=A, json={
    "nombre": "Vasos 12 oz", "categoria": "Empaques", "unidad_medida": "pza", "unidad_compra": "cja",
    "factor_conversion": 50, "es_perecedero": False, "minimo_reposicion": 100})
ok(r.status_code == 201, f"alta de «Vasos 12 oz» (pza, se compra por cja de 50): {r.status_code}")
with SessionLocal() as db:
    IDS = {i.nombre: i.id_insumo for i in db.scalars(select(Insumo))}


def recibir(insumo, cantidad, unidad):
    n = next(_n)
    return c.post("/api/almacen/recepcion", headers=A, json={
        "id_insumo": IDS[insumo], "codigo_lote": f"U-{n}", "cantidad_ingresada": cantidad, "unidad_compra": unidad,
        "costo_unitario": 10, "caducidad": CAD, "numero_factura": f"FAC-{n}"})


def lotes(insumo):
    with SessionLocal() as db:
        return db.scalar(select(func.count(LoteInsumo.id_lote)).where(LoteInsumo.id_insumo == IDS[insumo]))


print("== Conversiones válidas")
casos = [
    ("Vasos 12 oz", 2, "cja", 100), ("Vasos 12 oz", 30, "pza", 30),
    ("Leche entera", 2, "L", 2000), ("Leche entera", 500, "ml", 500), ("Leche entera", 1.5, "l", 1500),
    ("Harina de trigo", 1.5, "kg", 1500), ("Harina de trigo", 250, "g", 250),
    ("Huevo", 1, "cja", 30), ("Pan para panini", 2, "paq", 20),
]
for insumo, cant, unidad, esperado in casos:
    r = recibir(insumo, cant, unidad)
    ok(r.status_code == 201 and r.json().get("cantidad_guardada") == esperado,
       f"{cant} {unidad} de {insumo} = {esperado} {r.json().get('unidad_base', '')}: {r.status_code} {r.json().get('cantidad_guardada', r.json())}")

print("== Unidades incompatibles -> 400, sin crear lote")
invalidos = [("Leche entera", "kg"), ("Leche entera", "g"), ("Leche entera", "cja"), ("Harina de trigo", "L"),
             ("Vasos 12 oz", "kg"), ("Vasos 12 oz", "unidades"), ("Huevo", "paq"), ("Leche entera", "")]
for insumo, unidad in invalidos:
    antes = lotes(insumo)
    r = recibir(insumo, 1, unidad)
    det = r.json().get("detail", "")
    ok(r.status_code == 400 and "no es válida" in det and lotes(insumo) == antes,
       f"{insumo} con «{unidad}» -> 400: {det}")
r = recibir("Leche entera", 1, "kg")
ok("Usa una de estas: L, ml" in r.json()["detail"], "el mensaje lista las unidades válidas (L, ml)")

print("== Catálogo de recepción: unidades válidas por insumo")
cat = {i["nombre"]: i for i in c.get("/api/almacen/catalogos", headers=A).json()["insumos"]}
ok(cat["Vasos 12 oz"]["unidades"] == [{"unidad": "cja", "factor": 50.0}, {"unidad": "pza", "factor": 1.0}],
   f"Vasos 12 oz: {cat['Vasos 12 oz']['unidades']}")
ok(cat["Leche entera"]["unidades"] == [{"unidad": "L", "factor": 1000.0}, {"unidad": "ml", "factor": 1.0}],
   f"Leche entera: {cat['Leche entera']['unidades']}")
ok([u["unidad"] for u in cat["Harina de trigo"]["unidades"]] == ["kg", "g"], "Harina de trigo: kg, g")
ok([u["unidad"] for u in cat["Aceite vegetal (botella de 1 L)"]["unidades"]] == ["pza"], "Aceite (pza, compra pza): solo pza")

print("== recepcion.js llena el selector solo con esas unidades")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 2], catalogo = JSON.parse(process.argv[process.argv.length - 1]);
const elementos = {}, oyentes = {}, peticiones = [];
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", value: "", textContent: "", placeholder: "", style: {}, required: false,
  addEventListener(t, f) { (oyentes[id + ":" + t] = oyentes[id + ":" + t] || []).push(f); }, reset() {}, focus() {} };
const ctx = { console, URLSearchParams, setTimeout() {}, setInterval() {}, zonaNegocio: () => "America/Mexico_City", document: { addEventListener(t, f) { if (t === "DOMContentLoaded") ctx.alCargar = f; }, getElementById: el },
  window: { location: { search: "" } }, API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(),
  mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
  fetch: async (u, o = {}) => { peticiones.push({ u, o }); return { ok: true, status: 200, json: async () => u.includes("catalogos") ? catalogo : { lotes: [] } }; } };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/recepcion.js", "utf8"), ctx);
(async () => {
  ctx.alCargar();
  await new Promise(r => setTimeout(r, 20));
  const res = {};
  const vasos = catalogo.insumos.find(i => i.nombre === "Vasos 12 oz"), leche = catalogo.insumos.find(i => i.nombre === "Leche entera");
  el("rec-insumo").value = String(vasos.id_insumo); oyentes["rec-insumo:change"].forEach(f => f());
  res.vasos = [el("rec-unidad").innerHTML, el("rec-unidad").value];
  el("rec-insumo").value = String(leche.id_insumo); oyentes["rec-insumo:change"].forEach(f => f());
  res.leche = [el("rec-unidad").innerHTML, el("rec-unidad").value];
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de recepcion.js)")
else:
    catalogo = c.get("/api/almacen/catalogos", headers=A).json()
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ), json.dumps(catalogo)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        html_v, valor_v = res["vasos"]
        ok('value="cja"' in html_v and "1 cja = 50 pza" in html_v and 'value="pza"' in html_v and html_v.count("<option") == 2
           and valor_v == "cja", f"Vasos 12 oz: cja (1 cja = 50 pza) y pza; elegida «{valor_v}»")
        html_l, valor_l = res["leche"]
        ok(html_l.count("<option") == 2 and 'value="L"' in html_l and 'value="ml"' in html_l and "kg" not in html_l
           and valor_l == "L", f"Leche entera: L y ml, sin kg; elegida «{valor_l}»")
html = (RAIZ / "frontend" / "recepcion.html").read_text(encoding="utf-8")
ok('value="unidades"' not in html and 'value="kg">Kilogramos' not in html, "recepcion.html ya no trae una lista fija de unidades")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

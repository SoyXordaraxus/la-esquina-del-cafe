"""
Prueba de la nota de recepción (bug exploratorio 3; antes "No. de factura FAC-####").

RF 4 no pide factura (el tester lo marcó en CP-FUN-04). Ahora:
  - El campo se llama "Nota de recepción (opcional)" y se guarda en numero_factura (Diseño v2.1).
  - Es opcional (sin nota -> NULL, se muestra "—"), texto libre corto (máx. 30), sin formato FAC-.
  - Puede repetirse, también para el mismo insumo (RF 4 no exige que sea única): una misma
    factura trae varios lotes, p. ej. leche con dos caducidades. Lo que sigue siendo único por
    insumo es el código de lote (409).
  - Bajo el campo Lote hay una ayuda que explica qué es el lote.
  - recepcion.js envía la nota tal cual (o null) y ya no filtra a dígitos.

Uso (desde backend/):  python3 pruebas/prueba_nota_recepcion.py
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
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_nota_recepcion.db"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Insumo, LoteInsumo, MovimientoInventario  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base()
c = TestClient(app)
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
with SessionLocal() as db:
    ID_PAN = db.scalar(select(Insumo.id_insumo).where(Insumo.nombre == "Pan para panini"))
    ID_QUESO = db.scalar(select(Insumo.id_insumo).where(Insumo.nombre == "Queso para panini"))
CAD = str(hoy_local() + timedelta(days=5))
_lote = iter(range(1, 1000))


def recibir(nota=..., id_insumo=None, **extra):
    cuerpo = {"id_insumo": id_insumo or ID_PAN, "cantidad_ingresada": 1, "unidad_compra": "paq", "costo_unitario": 60,
              "caducidad": CAD, "codigo_lote": f"NR-{next(_lote):03d}", **extra}
    if nota is not ...:
        cuerpo["numero_factura"] = nota
    return c.post("/api/almacen/recepcion", headers=K, json=cuerpo)


def lote_guardado(id_lote):
    with SessionLocal() as db:
        return db.get(LoteInsumo, id_lote)


print("== Opcional")
for vacia, desc in ((..., "sin el campo"), (None, "null"), ("", "vacía"), ("    ", "solo espacios")):
    r = recibir(vacia)
    ok(r.status_code == 201 and lote_guardado(r.json()["id_lote"]).numero_factura is None, f"nota {desc} -> 201 y se guarda NULL")
lotes = {l["id_lote"]: l for l in c.get("/api/almacen/lotes", headers=A).json()["lotes"]}
ok(lotes[r.json()["id_lote"]]["numero_factura"] == "—", "la lista de lotes muestra «—» si no hay nota")
with SessionLocal() as db:
    mov = db.scalar(select(MovimientoInventario).where(MovimientoInventario.id_lote == r.json()["id_lote"]))
    ok(mov is not None and "Factura" not in mov.motivo and "None" not in mov.motivo, f"movimiento sin nota: «{mov and mov.motivo}»")

print("== Texto libre corto, sin formato FAC-")
for libre in ("1045", "Remisión A-77", "nota 12/11", "LA-001", "FAC-1045"):
    r = recibir(libre)
    ok(r.status_code == 201 and lote_guardado(r.json()["id_lote"]).numero_factura == libre, f"«{libre}» -> 201")
r = recibir("  Nota    de   entrega  9 ")
ok(r.status_code == 201 and lote_guardado(r.json()["id_lote"]).numero_factura == "Nota de entrega 9", "espacios de más se colapsan")
r = recibir("X" * 30)
ok(r.status_code == 201, "30 caracteres -> 201")
r = recibir("X" * 31)
ok(r.status_code == 400 and "30 caracteres" in r.json()["detail"], f"31 caracteres -> 400: {r.json().get('detail')}")
r = recibir("nota\x00rara")
ok(r.status_code == 400, "caracteres de control -> 400")
with SessionLocal() as db:
    mov = db.scalar(select(MovimientoInventario).order_by(MovimientoInventario.id_movimiento.desc()).where(
        MovimientoInventario.motivo.like("%Nota: Nota de entrega 9%")))
    ok(mov is not None, "el movimiento de entrada menciona la nota")

print("== Misma nota en varios lotes (misma factura), también del mismo insumo")
r = recibir("Remisión A-77")
ok(r.status_code == 201, f"misma nota, mismo insumo, otro lote -> 201 ({r.status_code} {r.json().get('detail', '')})")
CAD2 = str(hoy_local() + timedelta(days=9))
r2 = recibir("Remisión A-77", caducidad=CAD2)
ok(r2.status_code == 201, "misma factura, mismo insumo, otra caducidad -> 201 (dos lotes)")
ok(r.json()["id_lote"] != r2.json()["id_lote"] and str(lote_guardado(r2.json()["id_lote"]).caducidad) == CAD2,
   "cada recepción crea su propio lote con su caducidad")
r = recibir(" remisión   a-77 ")
ok(r.status_code == 201 and lote_guardado(r.json()["id_lote"]).numero_factura == "remisión a-77", "también con otras mayúsculas/espacios -> 201")
with SessionLocal() as db:
    misma = db.query(LoteInsumo).filter(LoteInsumo.id_insumo == ID_PAN, LoteInsumo.numero_factura.ilike("%a-77")).count()
ok(misma == 4, f"el insumo tiene 4 lotes con la nota «Remisión A-77» ({misma})")
r = recibir("Remisión A-77", id_insumo=ID_QUESO, unidad_compra="kg")
ok(r.status_code == 201, "misma nota para OTRO insumo -> 201")
ok(recibir("").status_code == 201 and recibir(None).status_code == 201, "varias recepciones sin nota no chocan entre sí")

print("== El código de lote sigue siendo único por insumo")
r = recibir("Remisión A-77", codigo_lote="LECHE-DOS")
ok(r.status_code == 201, "lote LECHE-DOS -> 201")
r = recibir("Remisión A-77", codigo_lote="leche-dos")
ok(r.status_code == 409 and "LECHE-DOS ya está registrado" in r.json()["detail"],
   f"mismo código de lote, mismo insumo -> 409: {r.json().get('detail')}")
r = recibir("Otra nota", codigo_lote="LECHE-DOS")
ok(r.status_code == 409, "el lote repetido se rechaza con cualquier nota")

print("== Pantalla")
html = (RAIZ / "frontend" / "recepcion.html").read_text(encoding="utf-8")
ok("Nota de recepción (opcional)" in html and "No. de factura" not in html and ">FAC-<" not in html,
   "etiqueta «Nota de recepción (opcional)», sin prefijo FAC-")
campo = html[html.index('id="rec-factura"'):html.index(">", html.index('id="rec-factura"'))]
ok("required" not in campo and "pattern" not in campo and 'maxlength="30"' in campo, "el campo no es obligatorio ni tiene patrón; máx. 30")
ok("Código impreso por el proveedor en el empaque (ej. LA-011126); identifica el grupo con la misma caducidad." in html,
   "ayuda bajo el campo Lote")
ok(">Nota de recepción</th>" in html, "columna «Nota de recepción» en la tabla de lotes")

NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 1];
const elementos = {}, oyentes = {}, peticiones = [];
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", value: "", textContent: "", placeholder: "", style: {}, required: false,
  addEventListener(t, f) { (oyentes[id + ":" + t] = oyentes[id + ":" + t] || []).push(f); }, reset() {}, focus() {} };
const ctx = { console, URLSearchParams, setTimeout() {}, setInterval() {}, zonaNegocio: () => "America/Mexico_City", document: { addEventListener(t, f) { if (t === "DOMContentLoaded") ctx.alCargar = f; }, getElementById: el },
  window: { location: { search: "" } }, API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(),
  mensajeError: (d, r) => r, mensajeExcepcion: (e, r) => r,
  fetch: async (u, o = {}) => { peticiones.push({ u, o }); return { ok: true, status: 201, json: async () => ({ insumos: [], proveedores: [], lotes: [], mensaje: "ok" }) }; } };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/recepcion.js", "utf8"), ctx);
(async () => {
  ctx.alCargar();
  await new Promise(r => setImmediate(r));
  const res = { oyenteFactura: Boolean(oyentes["rec-factura:input"]) };
  Object.assign(el("rec-insumo"), { value: "5" }); Object.assign(el("rec-cantidad"), { value: "1" });
  Object.assign(el("rec-unidad"), { value: "paq" }); Object.assign(el("rec-costo"), { value: "60" });
  Object.assign(el("rec-lote"), { value: "LA-011126" });
  const enviar = async valor => { el("rec-factura").value = valor; peticiones.length = 0;
    await Promise.all(oyentes["form-recepcion:submit"].map(f => f({ preventDefault() {} })));
    const post = peticiones.find(p => p.o.method === "POST"); return post ? JSON.parse(post.o.body).numero_factura : "SIN_POST"; };
  res.vacia = await enviar("   ");
  res.libre = await enviar("  Remisión   A-77 ");
  res.larga = await enviar("X".repeat(31));
  res.msgLarga = el("alerta-recepcion").innerHTML;
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de recepcion.js)")
else:
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-800:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["vacia"] is None, f"recepcion.js: nota vacía -> null ({res['vacia']!r})")
        ok(res["libre"] == "Remisión A-77", f"recepcion.js: envía el texto libre normalizado ({res['libre']!r})")
        ok(res["larga"] == "SIN_POST" and "30 caracteres" in res["msgLarga"], "recepcion.js: más de 30 caracteres no se envía")
        ok(not res["oyenteFactura"], "recepcion.js ya no filtra la nota a dígitos")

print("== Documentación")
readme = (RAIZ / "README.md").read_text(encoding="utf-8")
ok("Nota de recepción (opcional)" in readme and "`FAC-` + 3 a 8 dígitos" not in readme, "README describe la nota opcional")
ok("sin repetirse para el mismo insumo" not in readme and "puede repetirse" in readme, "README: la nota puede repetirse")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

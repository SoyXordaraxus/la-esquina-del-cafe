"""
Prueba: RF 7 CA2 / RF 9 CA3 (SRS v1.2) — nombres de los estados de la venta en pantalla.

RF 7 CA2: "Al registrarse el pago, la venta pasa a estado Finalizada."
RF 9 CA3: "La venta cambia de estado (Cancelada si se cancela completa; Con devolución si se
devuelven productos) y no se elimina."

Solo cambian las etiquetas visibles; en la base venta.estado sigue siendo
completada / devolucion_parcial / devuelta / cancelada.
  - historial_ventas.js: Finalizada, Con devolución, Con devolución (total), Cancelada
    (lista y detalle).
  - Reporte de ventas: columna "Ventas finalizadas" en la vista previa, el PDF y el CSV.
  - Ningún texto visible del frontend llama "completada" a una venta.

Uso (desde backend/):  python3 pruebas/prueba_estados_venta.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_estados_venta.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from database import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Venta  # noqa: E402
from services.tiempo import hoy_local  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)
A = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'admin@esquinadelcafe.mx', 'contrasena': 'admin123'}).json()['token']}"}
K = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'usuario': 'Osvaldo Vazquez', 'contrasena': 'cajero123'}).json()['token']}"}
PROD = {p["nombre"]: p["id_producto"] for p in c.get("/api/ventas/productos-disponibles", headers=K).json()["productos"]}
HOY = str(hoy_local())


def cobrar(n=1):
    r = c.post("/api/ventas/cobrar", headers=K, json={"forma_pago": "Tarjeta",
                                                    "detalles": [{"id_producto": PROD["Café americano"], "cantidad": n}]})
    assert r.status_code == 201, r.text
    return r.json()["id_venta"]


def detalle(id_venta):
    return c.get(f"/api/ventas/{id_venta}", headers=A).json()


def devolver(id_venta, cantidad):
    d = detalle(id_venta)["detalles"][0]
    return c.post(f"/api/ventas/{id_venta}/devolver", headers=A,
                  json={"motivo": "Devolución del cliente", "renglones": [{"id_detalle": d["id_detalle"], "cantidad": cantidad}]})


print("== Ventas en cada estado (valores en la base sin cambios)")
V_FIN = cobrar()
V_PARCIAL = cobrar(2)
ok(devolver(V_PARCIAL, 1).status_code == 200, "devolución de 1 de 2")
V_TOTAL = cobrar()
ok(devolver(V_TOTAL, 1).status_code == 200, "devolución de todo")
V_CANC = cobrar()
ok(c.post(f"/api/ventas/{V_CANC}/cancelar", headers=A, json={"motivo": "Error de captura"}).status_code == 200, "cancelación")
with SessionLocal() as db:
    estados = {v.id_venta: v.estado for v in db.query(Venta).all()}
ESPERADO_BD = {V_FIN: "completada", V_PARCIAL: "devolucion_parcial", V_TOTAL: "devuelta", V_CANC: "cancelada"}
ok(all(estados[k] == v for k, v in ESPERADO_BD.items()), f"venta.estado en la base sigue igual: {estados}")
ok(set(estados.values()) <= {"completada", "devolucion_parcial", "devuelta", "cancelada"}, "solo los 4 valores de siempre")

print("== historial_ventas.js: etiquetas en pantalla")
ESPERADO_PANTALLA = {V_FIN: "Finalizada", V_PARCIAL: "Con devolución", V_TOTAL: "Con devolución (total)", V_CANC: "Cancelada"}
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const [argHistorial, argDetalles, raiz] = process.argv.slice(-3);
const historial = JSON.parse(argHistorial), detalles = JSON.parse(argDetalles);
const elementos = {};
const el = id => elementos[id] = elementos[id] || { id, innerHTML: "", textContent: "", value: "", style: {}, className: "",
  classList: { add() {}, remove() {}, toggle() {} }, addEventListener() {}, querySelectorAll: () => [] };
const ctx = { console, setTimeout() {}, setInterval() {}, URLSearchParams, window: { location: { search: "" } },
  document: { addEventListener() {}, getElementById: el, querySelectorAll: () => [], querySelector: () => null },
  fetch: async url => {
    const m = /\/api\/ventas\/(\d+)$/.exec(url);
    const datos = m ? detalles[m[1]] : historial;
    return { ok: true, status: 200, json: async () => datos };
  },
  API_BASE: "", escaparHtml: t => String(t), leerJsonSeguro: async r => r.json(), mensajeError: (d, r) => r,
  mensajeExcepcion: (e, r) => r, abrirModal() {}, cerrarModal() {}, mostrarConfirmacion() {}, mostrarToast() {},
  obtenerUsuario: () => ({ rol: "Administrador" }), hoyNegocioISO: () => "2026-12-02", fechaHoraNegocio: x => String(x) };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(raiz + "/frontend/js/historial_ventas.js", "utf8"), ctx);
(async () => {
  await vm.runInContext("cargarVentas()", ctx);
  const filas = el("tabla-ventas-body").innerHTML;
  const titulos = {};
  for (const id of Object.keys(detalles)) {
    await vm.runInContext(`verDetalle(${id})`, ctx);
    titulos[id] = el("detalle-titulo").textContent;
  }
  // CP-INT-06: filtro por estado en el cliente, sin volver a pedir el historial
  const porEstado = {};
  for (const estado of ["", "completada", "devolucion_parcial", "devuelta", "cancelada"]) {
    el("filtro-estado").value = estado;
    vm.runInContext("pintarVentas()", ctx);
    porEstado[estado] = { filas: el("tabla-ventas-body").innerHTML, contador: el("ventas-contador").textContent };
  }
  vm.runInContext("ventasCargadas = ventasCargadas.filter(v => v.estado === 'completada')", ctx);
  el("filtro-estado").value = "cancelada";
  vm.runInContext("pintarVentas()", ctx);
  porEstado.vacio = { filas: el("tabla-ventas-body").innerHTML, contador: el("ventas-contador").textContent };
  console.log(JSON.stringify({ filas, titulos, porEstado }));
})().catch(e => { console.error(e); process.exit(1); });
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de historial_ventas.js)")
else:
    historial = c.get("/api/ventas/historial", headers=A, params={"fecha": HOY}).json()
    detalles = {str(i): detalle(i) for i in ESPERADO_PANTALLA}
    salida = subprocess.run([NODE, "-e", SCRIPT, json.dumps(historial), json.dumps(detalles), str(RAIZ)],
                            capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        filas = {int(re.search(r"<td>#(\d+)</td>", f).group(1)): f for f in res["filas"].split("<tr")[1:] if "<td>#" in f}
        for id_venta, texto in ESPERADO_PANTALLA.items():
            badge = re.search(r'<span class="badge [^"]*">([^<]*)</span>', filas.get(id_venta, ""))
            ok(badge is not None and badge.group(1) == texto,
               f"lista: {ESPERADO_BD[id_venta]} -> «{badge.group(1) if badge else '?'}» (esperado «{texto}»)")
            ok(res["titulos"][str(id_venta)].endswith(f"· {texto}"), f"detalle: «{res['titulos'][str(id_venta)]}»")
        ok(not re.search(r"completad|Devuelta|Devolución parcial", res["filas"]), "la lista no muestra los nombres anteriores")

        print("== historial_ventas.js: «Cancelar» solo en Finalizada (SRS v1.3 RF 9, CP-FUN-09)")
        for id_venta, estado in ESPERADO_BD.items():
            fila = filas.get(id_venta, "")
            ok(("abrirCancelacion(" in fila) == (estado == "completada"), f"{estado}: botón Cancelar {'sí' if estado == 'completada' else 'no'}")
            ok(("abrirDevolucion(" in fila) == (estado in ("completada", "devolucion_parcial")),
               f"{estado}: botón Devolver {'sí' if estado in ('completada', 'devolucion_parcial') else 'no'}")

        print("== historial_ventas.js: filtro por estado (CP-INT-06)")
        html = (RAIZ / "frontend" / "ventas.html").read_text(encoding="utf-8")
        ok('<select id="filtro-estado">' in html and '<label for="filtro-estado">Estado</label>' in html, "ventas.html tiene el select «Estado»")
        for valor, texto in (("", "Todos los estados"), ("completada", "Finalizada"), ("devolucion_parcial", "Con devolución"),
                             ("devuelta", "Con devolución (total)"), ("cancelada", "Cancelada")):
            ok(f'<option value="{valor}">{texto}</option>' in html, f"opción «{texto}»")
        total_dia = len(historial)
        ok(res["porEstado"][""]["contador"] == f"Mostrando {total_dia} de {total_dia} ventas", f"todos: {res['porEstado']['']['contador']}")
        for id_venta, estado in ESPERADO_BD.items():
            p = res["porEstado"][estado]
            ids = [int(x) for x in re.findall(r"<td>#(\d+)</td>", p["filas"])]
            esperados = [v["id_venta"] for v in historial if v["estado"] == estado]
            ok(ids == esperados and id_venta in ids, f"{estado}: solo esas ventas {ids}")
            ok(p["contador"] == f"Mostrando {len(esperados)} de {len(esperados)} ventas", f"{estado}: {p['contador']}")
        ok("No hay ventas con este estado." in res["porEstado"]["vacio"]["filas"]
           and res["porEstado"]["vacio"]["contador"] == "Mostrando 0 de 0 ventas", "sin ventas en ese estado -> renglón «No hay ventas con este estado.»")

print("== Reporte de ventas: «Ventas finalizadas»")
periodo = {"fecha_inicio": HOY, "fecha_fin": HOY}
v = c.get("/api/admin/reportes", headers=A, params={"tipo": "ventas", **periodo}).json()
ok(v["columnas"][1] == "Ventas finalizadas", f"vista previa: {v['columnas']}")
ok(int(v["total"][1]) == 2, f"cuenta las finalizadas y con devolución parcial ({v['total'][1]})")
r = c.get("/api/admin/reportes/exportar", headers=A, params={"tipo": "ventas", "formato": "csv", **periodo})
filas_csv = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
ok(any("Ventas finalizadas" in f for f in filas_csv) and not any("Ventas completadas" in f for f in filas_csv),
   "CSV con la columna «Ventas finalizadas»")
r = c.get("/api/admin/reportes/exportar", headers=A, params={"tipo": "ventas", "formato": "pdf", **periodo})
crudo = b""
for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", r.content, re.S):
    try:
        crudo += zlib.decompress(stream)
    except zlib.error:
        crudo += stream
texto_pdf = re.sub(rb"\)\s*Tj\s*(?:-?[\d.]+\s+-?[\d.]+\s+Td\s*)?\(", b"", crudo).decode("latin-1")
ok("Ventas finalizadas" in texto_pdf and "Ventas completadas" not in texto_pdf, "PDF con la columna «Ventas finalizadas»")

print("== Ningún texto visible llama «completada» a una venta")
hallazgos = []
for archivo in sorted(list((RAIZ / "frontend").glob("*.html")) + list((RAIZ / "frontend" / "js").glob("*.js"))):
    for n, linea in enumerate(archivo.read_text(encoding="utf-8").splitlines(), 1):
        # Solo cadenas con mayúscula inicial o texto libre; las claves/valores de la base (completada) no se muestran
        if re.search(r"[\"'`>][^\"'`<]*\b[Cc]ompletad[ao]s?\b[^\"'`<]*\s[^\"'`<]*[\"'`<]|\bCompletad[ao]s?\b", linea):
            hallazgos.append(f"{archivo.name}:{n}: {linea.strip()[:100]}")
ok(not hallazgos, f"sin «Completada(s)» visible en el frontend: {hallazgos}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba de la dirección del API en config.js (bug exploratorio 10).

config.js fijaba PUERTO_API = "8000": con PUERTO=8080 la página (servida por FastAPI en 8080)
llamaba al 8000 y el login fallaba. Ahora:
  - FastAPI responde /servidor-api.js (window.SERVIDO_POR_FASTAPI = true) y todas las páginas lo
    cargan antes de config.js; si la marca existe, API_BASE = origin, sea cual sea el puerto;
  - el puerto fijo solo se usa con file:// y servidores estáticos externos (Live Server...),
    donde /servidor-api.js no existe.

Uso (desde backend/):  python3 pruebas/prueba_puerto_api.py
Usa una base SQLite temporal (o DATABASE_URL si se define, debe estar vacía).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_puerto_api.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)

print("== FastAPI responde la marca /servidor-api.js")
c = TestClient(app, base_url="http://127.0.0.1:8080")
r = c.get("/servidor-api.js")
ok(r.status_code == 200 and "javascript" in r.headers["content-type"] and r.text.strip() == "window.SERVIDO_POR_FASTAPI = true;",
   f"200 {r.headers.get('content-type')}: {r.text.strip()}")
ok(r.headers.get("cache-control") == "no-cache", "sin caché vieja")
ok(not (RAIZ / "frontend" / "servidor-api.js").exists(), "no existe como archivo estático (un servidor externo no la tiene)")
r = c.post("/api/auth/login", json={"usuario": "admin@esquinadelcafe.mx", "contrasena": "admin123"})
ok(r.status_code == 200 and r.json().get("token"), "el login en el mismo origen (puerto 8080) funciona")

print("== Todas las páginas cargan la marca justo antes de config.js")
paginas = sorted((RAIZ / "frontend").glob("*.html"))
mal = []
for html in paginas:
    scripts = re.findall(r'<script src="([^"]+)"', html.read_text(encoding="utf-8"))
    i = scripts.index("js/config.js") if "js/config.js" in scripts else -1
    if i < 1 or scripts[i - 1] != "servidor-api.js":
        mal.append(html.name)
ok(not mal, f"{len(paginas)} páginas con servidor-api.js antes de config.js; sin ella: {mal}")

print("== config.js: API_BASE según cómo se abrió la página")
NODE = shutil.which("node")
SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
const raiz = process.argv[process.argv.length - 1];
const fuente = fs.readFileSync(raiz + "/frontend/js/config.js", "utf8");
function apiBase(href, marca) {
  const u = new URL(href);
  const window = { location: { protocol: u.protocol, hostname: u.hostname, port: u.port, origin: u.protocol === "file:" ? "null" : u.origin,
                               pathname: u.pathname }, fetch: async () => ({}) };
  if (marca) window.SERVIDO_POR_FASTAPI = true;
  const ctx = { window, localStorage: { getItem: () => null, removeItem() {}, setItem() {} }, console, URL, Intl, document: {} };
  vm.createContext(ctx);
  vm.runInContext(fuente + "\n;this.__API_BASE = API_BASE;", ctx);
  return ctx.__API_BASE;
}
console.log(JSON.stringify({
  fastapi8080: apiBase("http://127.0.0.1:8080/login.html", true),
  fastapi8000: apiBase("http://127.0.0.1:8000/login.html", true),
  red8080: apiBase("http://192.168.1.20:8080/caja.html", true),
  codespaces8080: apiBase("https://mi-espacio-8080.app.github.dev/login.html", true),
  proxy: apiBase("https://cafe.example.mx/login.html", true),
  archivo: apiBase("file:///C:/cafe/frontend/login.html", false),
  liveServer: apiBase("http://127.0.0.1:5500/frontend/login.html", false),
  codespacesEstatico: apiBase("https://mi-espacio-5500.app.github.dev/frontend/login.html", false),
}));
"""
if not NODE:
    print("  (Node no está instalado: se omite la parte de config.js)")
else:
    salida = subprocess.run([NODE, "-e", SCRIPT, str(RAIZ)], capture_output=True, text=True)
    if salida.returncode != 0:
        ok(False, "Node falló: " + salida.stderr[-1200:])
    else:
        res = json.loads(salida.stdout.strip().splitlines()[-1])
        ok(res["fastapi8080"] == "http://127.0.0.1:8080", f"FastAPI con PUERTO=8080 -> {res['fastapi8080']} (antes iba al 8000)")
        ok(res["fastapi8000"] == "http://127.0.0.1:8000", f"FastAPI en 8000 -> {res['fastapi8000']}")
        ok(res["red8080"] == "http://192.168.1.20:8080", f"desde otra máquina de la red -> {res['red8080']}")
        ok(res["codespaces8080"] == "https://mi-espacio-8080.app.github.dev", f"Codespaces en 8080 -> {res['codespaces8080']}")
        ok(res["proxy"] == "https://cafe.example.mx", f"detrás de un proxy -> {res['proxy']}")
        ok(res["archivo"] == "http://127.0.0.1:8000", f"file:// -> {res['archivo']} (puerto fijo)")
        ok(res["liveServer"] == "http://127.0.0.1:8000", f"Live Server (5500) -> {res['liveServer']} (puerto fijo)")
        ok(res["codespacesEstatico"] == "https://mi-espacio-8000.app.github.dev", f"servidor estático en Codespaces -> {res['codespacesEstatico']}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

"""
Prueba de la caché del navegador para el frontend (bug exploratorio 5).

Un compañero seguía viendo el comportamiento viejo de usuarios.html porque el navegador
guardaba los .js/.css: main.py solo evitaba la caché de los .html. Ahora:
  - .js y .css llevan Cache-Control: no-cache (revalidar en cada carga) y ETag;
  - si el archivo no cambió, la revalidación responde 304 (no se descarga de nuevo);
  - si el archivo cambió (actualización del sistema), la misma revalidación trae la versión
    nueva (200 con otro ETag);
  - los .html siguen con no-store.

Uso (desde backend/):  python3 pruebas/prueba_cache_estaticos.py
Usa una base SQLite temporal (o DATABASE_URL si se define).
"""
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "backend"))
if not os.getenv("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/prueba_cache.db"

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from main import app  # noqa: E402

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


seed.poblar_base(con_ventas=False)
c = TestClient(app)

print("== .js y .css: revalidar siempre (no-cache) con ETag")
for ruta in ("/js/usuarios.js", "/js/menu.js", "/js/config.js", "/css/estilos.css"):
    r = c.get(ruta)
    ok(r.status_code == 200 and r.headers.get("cache-control") == "no-cache" and r.headers.get("etag"),
       f"{ruta}: Cache-Control «{r.headers.get('cache-control')}», ETag {r.headers.get('etag')}")

print("== Revalidación: 304 si no cambió, versión nueva si cambió")
r = c.get("/js/usuarios.js")
etag = r.headers["etag"]
r2 = c.get("/js/usuarios.js", headers={"If-None-Match": etag})
ok(r2.status_code == 304 and not r2.content, "sin cambios -> 304 sin cuerpo (no se vuelve a descargar)")
archivo = RAIZ / "frontend" / "js" / "usuarios.js"
original = archivo.stat()
try:
    os.utime(archivo, (original.st_atime, original.st_mtime + 60))   # "se actualizó el sistema"
    r3 = c.get("/js/usuarios.js", headers={"If-None-Match": etag})
    ok(r3.status_code == 200 and r3.headers.get("etag") != etag and r3.content,
       f"archivo actualizado -> 200 con ETag nuevo ({r3.headers.get('etag')}): el navegador recibe la versión nueva")
finally:
    os.utime(archivo, (original.st_atime, original.st_mtime))
ok(archivo.stat().st_mtime == original.st_mtime, "la fecha del archivo quedó como estaba")

print("== .html sigue sin caché")
for ruta in ("/login.html", "/usuarios.html"):
    r = c.get(ruta)
    ok(r.status_code == 200 and r.headers.get("cache-control") == "no-store", f"{ruta}: «{r.headers.get('cache-control')}»")

print("== Todas las páginas cargan sus .js/.css desde el mismo servidor (sin CDN con caché propia)")
import re  # noqa: E402
externos = []
for html in (RAIZ / "frontend").glob("*.html"):
    for src in re.findall(r'<(?:script[^>]*src|link[^>]*href)="([^"]+\.(?:js|css))[^"]*"', html.read_text(encoding="utf-8")):
        if src.startswith(("http:", "https:", "//")):
            externos.append(f"{html.name}: {src}")
ok(not externos, f"sin scripts/estilos externos: {externos}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

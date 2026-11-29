"""
Prueba de los textos de la pantalla de Respaldos: sin términos técnicos (".SQL", "tablas")
para el usuario del negocio.

Uso (desde backend/):  python3 pruebas/prueba_respaldos_texto.py
"""
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


def texto_visible(html: str) -> str:
    html = re.sub(r"<script.*?</script>|<style.*?</style>|<!--.*?-->", " ", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", html)


pagina = texto_visible((RAIZ / "frontend" / "respaldos.html").read_text(encoding="utf-8"))
js = (RAIZ / "frontend" / "js" / "respaldos.js").read_text(encoding="utf-8")
botones = " ".join(re.findall(r">([^<>]*)</a>", js))

ok(".SQL" not in pagina.upper().replace("MYSQL", ""), "respaldos.html no menciona el formato .SQL")
ok("14 tablas" not in pagina and "tablas" not in pagina.lower(), "respaldos.html no habla de tablas")
ok("copia completa de la información del sistema" in pagina, "describe el respaldo como copia completa de la información del sistema")
ok(".SQL" not in botones.upper(), f"el botón de descarga no dice .SQL: {botones.strip()!r}")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

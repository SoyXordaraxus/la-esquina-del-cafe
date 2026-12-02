"""
Prueba: RNF 4 (SRS v1.2) — terminología de interfaz.

"Todos los textos, menús y alertas visibles al usuario deben usar exclusivamente el vocabulario
del negocio: insumo, receta, comanda, merma, lote. Se prohíben los términos técnicos: tabla,
campo, consulta, llave e índice. CA1: ningún texto, menú ni alerta visible al usuario contiene
los términos prohibidos."
Además de esos, tampoco se muestra "base de datos" (se dice "copia de seguridad" o "información
del sistema"). Los mensajes del log del servidor (logger.*) no son texto visible.

Recorre:
  - frontend/*.html: texto visible (sin <script> ni <style>) y atributos que se muestran
    (placeholder, title, aria-label, alt, value de botones);
  - frontend/js/*.js: todas las cadenas ("...", '...', `...`) fuera de comentarios. Si la cadena
    trae HTML se toma solo su texto y sus atributos visibles. Se ignoran las cadenas que son
    código (ids, clases, selectores, rutas: una sola "palabra" en minúsculas sin espacios);
  - mensajes del backend (detail de los errores, textos de bitácora y reportes): todas las
    cadenas de backend/services, backend/routes y main.py salvo docstrings.
Los ids, clases CSS y nombres de variables (tabla-contenedor, class="campo") NO son texto visible.

Además, en el Semáforo los insumos no se llaman "productos" (producto = lo que se vende).

Uso (desde backend/):  python3 pruebas/prueba_terminologia.py
"""
import ast
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
FRONT = RAIZ / "frontend"
BACK = RAIZ / "backend"

# Palabra completa; no cuenta si va pegada a guion, guion bajo, # o punto (tabla-contenedor, #tabla-x, .campo)
# "base de datos" también es término técnico: en pantalla se dice "copia de seguridad" o "información del sistema"
PROHIBIDOS = re.compile(r"(?<![\w\-#.])(tablas?|campos?|consultas?|consult(?:ar|e|o|ando|ado|ada)|llaves?|[íi]ndices?"
                        r"|bases?\s+de\s+datos)(?![\w\-])",
                        re.IGNORECASE)
ATRIBUTOS_VISIBLES = {"placeholder", "title", "aria-label", "alt"}

fallas = []


def ok(cond, msg):
    print(("  OK    " if cond else "  FALLA ") + msg)
    if not cond:
        fallas.append(msg)


class TextoVisible(HTMLParser):
    """Junta el texto visible y los atributos que se muestran; ignora <script> y <style>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.textos, self._oculto = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._oculto += 1
        a = dict(attrs)
        for nombre, valor in attrs:
            if valor and (nombre in ATRIBUTOS_VISIBLES or
                          (nombre == "value" and tag == "input" and a.get("type") in ("button", "submit", "reset"))):
                self.textos.append(valor)

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._oculto:
            self._oculto -= 1

    def handle_data(self, data):
        if not self._oculto and data.strip():
            self.textos.append(data)


def texto_de_html(fragmento: str) -> list:
    p = TextoVisible()
    p.feed(fragmento)
    p.close()
    return p.textos


PREVIOS_REGEX = set("(,=:[!&|?{};+-*%<>~^") | {""}


def cadenas_js(src: str) -> list:
    """(línea, texto) de cada cadena del archivo, sin comentarios. En `...` los ${} se cambian por un espacio."""
    res, i, n, previo = [], 0, len(src), ""

    def linea(pos):
        return src.count("\n", 0, pos) + 1

    def leer_template(i):
        """i apunta después del ` de apertura. Regresa (texto, i después del ` de cierre)."""
        partes = []
        while i < n:
            ch = src[i]
            if ch == "\\":
                partes.append(src[i:i + 2])
                i += 2
            elif ch == "`":
                return "".join(partes), i + 1
            elif ch == "$" and src[i + 1:i + 2] == "{":
                partes.append(" ")
                i = leer_codigo(i + 2, hasta_llave=True)
            else:
                partes.append(ch)
                i += 1
        return "".join(partes), i

    def leer_codigo(i, hasta_llave=False):
        nonlocal previo
        prof = 0
        while i < n:
            ch = src[i]
            if ch in " \t\r\n":
                i += 1
                continue
            if src.startswith("//", i):
                i = src.find("\n", i)
                i = n if i < 0 else i
                continue
            if src.startswith("/*", i):
                i = src.find("*/", i + 2)
                i = n if i < 0 else i + 2
                continue
            if ch in "\"'":
                inicio, j = i, i + 1
                while j < n and src[j] != ch:
                    j += 2 if src[j] == "\\" else 1
                res.append((linea(inicio), src[i + 1:j]))
                i, previo = j + 1, "s"
                continue
            if ch == "`":
                inicio = i
                texto, i = leer_template(i + 1)
                res.append((linea(inicio), texto))
                previo = "s"
                continue
            if ch == "/" and previo in PREVIOS_REGEX:      # regex literal
                j, en_clase = i + 1, False
                while j < n:
                    c = src[j]
                    if c == "\\":
                        j += 2
                        continue
                    if c == "[":
                        en_clase = True
                    elif c == "]":
                        en_clase = False
                    elif c == "/" and not en_clase:
                        break
                    elif c == "\n":
                        break
                    j += 1
                i, previo = j + 1, "r"
                continue
            if hasta_llave:
                if ch == "{":
                    prof += 1
                elif ch == "}":
                    if prof == 0:
                        return i + 1
                    prof -= 1
            previo = ch if not (ch.isalnum() or ch in "_$") else "w"
            # palabras clave tras las que puede venir una regex
            if previo == "w":
                m = re.match(r"[\w$]+", src[i:])
                palabra = m.group(0)
                previo = "" if palabra in ("return", "typeof", "case", "in", "of", "new", "delete", "void") else "w"
                i += len(palabra)
                continue
            i += 1
        return i

    leer_codigo(0)
    return res


def es_codigo(texto: str) -> bool:
    """ids, clases, selectores, rutas, claves: sin espacios y sin mayúsculas ni acentos."""
    t = texto.strip()
    return bool(t) and not re.search(r"\s", t) and t == t.lower() and not re.search(r"[áéíóúñ¿¡]", t)


def visibles_de_cadena(texto: str) -> list:
    if es_codigo(texto):
        return []
    return [t for t in (texto_de_html(texto) if "<" in texto else [texto]) if not es_codigo(t)]


hallazgos = []

print("== frontend/*.html")
for archivo in sorted(FRONT.glob("*.html")):
    contenido = archivo.read_text(encoding="utf-8")
    for t in texto_de_html(contenido):
        for m in PROHIBIDOS.finditer(t):
            hallazgos.append(f"{archivo.name}: «{m.group(0)}» en «{' '.join(t.split())[:90]}»")
    # Los <script> en línea (si hubiera) se revisan como JS
    for bloque in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", contenido, re.S | re.I):
        for ln, cad in cadenas_js(bloque):
            for t in visibles_de_cadena(cad):
                for m in PROHIBIDOS.finditer(t):
                    hallazgos.append(f"{archivo.name} (script): «{m.group(0)}» en «{' '.join(t.split())[:90]}»")

print("== frontend/js/*.js")
for archivo in sorted((FRONT / "js").glob("*.js")):
    for ln, cad in cadenas_js(archivo.read_text(encoding="utf-8")):
        for t in visibles_de_cadena(cad):
            for m in PROHIBIDOS.finditer(t):
                hallazgos.append(f"js/{archivo.name}:{ln}: «{m.group(0)}» en «{' '.join(t.split())[:90]}»")

print("== backend (mensajes al usuario)")
for archivo in sorted(list((BACK / "services").glob("*.py")) + list((BACK / "routes").glob("*.py")) + [BACK / "main.py"]):
    arbol = ast.parse(archivo.read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(arbol)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                  and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    # Los mensajes del log (logger.info/warning/exception...) van a la consola del servidor, no a la pantalla
    de_log = {id(c) for n in ast.walk(arbol)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
              and n.func.value.id.endswith("logger")
              for arg in n.args for c in ast.walk(arg)}
    # Sentencias SQL del volcado de respaldos y nombres internos no son texto visible
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and id(nodo) not in docstrings | de_log:
            if re.match(r"\s*(SHOW|SELECT|INSERT|DROP|CREATE|ALTER|UPDATE|DELETE)\b", nodo.value):
                continue
            for m in PROHIBIDOS.finditer(nodo.value):
                hallazgos.append(f"{archivo.relative_to(RAIZ)}:{nodo.lineno}: «{m.group(0)}» en «{nodo.value[:90]}»")

for h in hallazgos:
    print("     " + h)
ok(not hallazgos, f"ningún texto visible usa tabla, campo, consulta/consultar, llave, índice ni base de datos ({len(hallazgos)} hallazgos)")

print("== El detector funciona (casos de control)")
ok(PROHIBIDOS.search("Consulta de ventas") and PROHIBIDOS.search("El campo perecedero") and PROHIBIDOS.search("Índice")
   and PROHIBIDOS.search("No se pudo consultar") and PROHIBIDOS.search("la llave"), "detecta los términos, con mayúsculas y acentos")
ok(PROHIBIDOS.search("Respaldar base de datos ahora") and PROHIBIDOS.search("Bases  de datos")
   and not PROHIBIDOS.search("Hacer copia de seguridad ahora") and not PROHIBIDOS.search("con base en los datos"),
   "detecta «base de datos» y no confunde «copia de seguridad»")
ok(not PROHIBIDOS.search("tabla-contenedor") and not PROHIBIDOS.search("#tabla-ventas") and not PROHIBIDOS.search("_campoApi"),
   "no confunde ids ni clases")
ok(texto_de_html('<div class="campo"><label title="Tabla">Hola</label></div>') == ["Tabla", "Hola"],
   "en HTML toma texto y atributos visibles, no clases")
ok([c for _, c in cadenas_js('// "Consulta"\nconst a = "Hola"; /* \'tabla\' */ x = /"/g; y = `A ${f("b")} C`;')]
   == ["Hola", "b", "A   C"], "en JS ignora comentarios y regex, y separa los ${} de las plantillas")
ok(visibles_de_cadena("tabla-ventas") == [] and visibles_de_cadena("campo") == [] and
   visibles_de_cadena("<td class=\"campo\">Consultar detalle</td>") == ["Consultar detalle"],
   "ignora cadenas de código y toma el texto de los fragmentos HTML")

print("== Semáforo: los insumos no se llaman «productos»")
sem_html = (FRONT / "semaforo.html").read_text(encoding="utf-8")
sem_js = (FRONT / "js" / "semaforo.js").read_text(encoding="utf-8")
visibles_sem = texto_de_html(sem_html) + [t for _, c in cadenas_js(sem_js) for t in visibles_de_cadena(c)]
con_producto = [t for t in visibles_sem if re.search(r"\bproductos?\b", t, re.I)]
ok(not con_producto, f"semaforo.html/semaforo.js no muestran «producto(s)»: {con_producto}")
ok(any(re.search(r"\binsumos?\b", t, re.I) for t in visibles_sem), "usan «insumo(s)»")

print()
print("RESULTADO:", "TODO OK" if not fallas else f"{len(fallas)} FALLA(S)")
sys.exit(1 if fallas else 0)

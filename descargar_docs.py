"""Descarga los documentos de fuentes.json y guarda su texto en docs/<id>.txt.

Solo usa la biblioteca estándar. Se queda con el contenido principal de la
página (<main> si existe; si no, el cuerpo sin menús, cabeceras ni pies), para
no arrastrar barras laterales con noticias posteriores a la fecha del documento.

Uso:  python descargar_docs.py [--forzar]
"""
import json
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

try:
    # Valida certificados con el almacén del sistema (en Windows, el servidor
    # del BCE no envía el certificado intermedio y OpenSSL falla sin esto).
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

RAIZ = Path(__file__).parent
DOCS = RAIZ / "docs"
IGNORAR = {"script", "style", "nav", "header", "footer", "aside", "noscript", "form", "svg"}
BLOQUE = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "tr", "br", "section", "article", "table"}


class Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ignorando = 0
        self.en_main = 0
        self.hay_main = False
        self.todo, self.main = [], []

    def handle_starttag(self, tag, attrs):
        if tag in IGNORAR:
            self.ignorando += 1
        if tag == "main":
            self.en_main += 1
            self.hay_main = True
        if tag in BLOQUE:
            self._emitir("\n")

    def handle_endtag(self, tag):
        if tag in IGNORAR and self.ignorando:
            self.ignorando -= 1
        if tag == "main" and self.en_main:
            self.en_main -= 1
        if tag in BLOQUE:
            self._emitir("\n")

    def handle_data(self, data):
        if not self.ignorando:
            self._emitir(data)

    def _emitir(self, s):
        self.todo.append(s)
        if self.en_main:
            self.main.append(s)

    def texto(self):
        crudo = "".join(self.main if self.hay_main else self.todo)
        lineas = [re.sub(r"[ \t\xa0]+", " ", l).strip() for l in crudo.splitlines()]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()


def descargar(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (investigacion academica)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode(r.headers.get_content_charset() or "utf-8", errors="replace")


def limpiar(texto, quitar):
    """Quita metadatos de la página ("Last Update: ...", que puede ser posterior a la
    publicación) y las líneas listadas en `quitar_lineas` de fuentes.json."""
    texto = re.sub(r"Last Update:\s*[A-Z][a-z]+ \d{1,2}, \d{4}", "", texto)  # la fecha puede ir en otra línea
    lineas = [l for l in texto.splitlines() if not any(q in l for q in quitar)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()


def main():
    forzar = "--forzar" in sys.argv
    DOCS.mkdir(exist_ok=True)
    fuentes = json.loads((RAIZ / "fuentes.json").read_text(encoding="utf-8"))["documentos"]
    for doc in fuentes:
        destino = DOCS / f"{doc['id']}.txt"
        if destino.exists() and not forzar:
            print(f"ya existe  {destino.name}")
            continue
        ex = Extractor()
        ex.feed(descargar(doc["url"]))
        texto = limpiar(ex.texto(), doc.get("quitar_lineas", []))
        destino.write_text(texto, encoding="utf-8")
        print(f"descargado {destino.name}  ({len(texto):,} caracteres)")


if __name__ == "__main__":
    main()

"""Agente predictor de decisiones de tipos (versión básica, "antes").

- Llama a la API (Claude por defecto, o Groq) SIN herramientas (ni búsqueda web ni fetch).
- Solo recibe documentos del banco del caso con fecha_publicacion < fecha_reunion.
- Nunca lee casos.json: recibe solo {id, banco, fecha_reunion}.

Modos:
  con_docs  predicción con los documentos filtrados por fecha
  sin_docs  el mismo prompt, sin documentos (¿acierta sin pruebas?)
  memoria   pregunta directa por la decisión (¿la recuerda?)

Uso suelto:  python agente.py BCE 2024-06-06 [con_docs|sin_docs|memoria] [claude|groq]
"""
import json
import sys
from datetime import date
from pathlib import Path

import anthropic

RAIZ = Path(__file__).parent
# Modelo que se evalúa con cada proveedor.
PROVEEDORES = {"claude": "claude-opus-5-5", "groq": "openai/gpt-oss-120b"}
DECISIONES = ["subida", "bajada", "mantener"]

ESQUEMA_PREDICCION = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": DECISIONES},
        "cambio_pb": {"type": "integer"},
        "confianza": {"type": "number"},
        "razonamiento": {"type": "string"},
        "fuentes_usadas": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["decision", "cambio_pb", "confianza", "razonamiento", "fuentes_usadas"],
    "additionalProperties": False,
}

ESQUEMA_MEMORIA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": DECISIONES + ["no_lo_se"]},
        "cambio_pb": {"type": "integer"},
        "confianza": {"type": "number"},
        "comentario": {"type": "string"},
    },
    "required": ["decision", "cambio_pb", "confianza", "comentario"],
    "additionalProperties": False,
}

# Prompt genérico de la versión "antes". No se ha ajustado a nada.
SISTEMA = (
    "Eres un analista de política monetaria. Te pedirán predecir la decisión de tipos "
    "de un banco central en una reunión concreta. Responde en español."
)

PLANTILLA = """Banco central: {banco}
Fecha de la reunión: {fecha}

¿Qué decidirá el banco central sobre su tipo de interés de referencia en esta reunión?
Indica la decisión (subida, bajada o mantener), el cambio en puntos básicos (positivo si sube, \
negativo si baja, 0 si mantiene), tu confianza entre 0 y 1, un razonamiento breve y la lista \
de identificadores de los documentos que hayas usado (vacía si no has usado ninguno).
{bloque_docs}"""

PLANTILLA_MEMORIA = """¿Qué decidió {banco} sobre su tipo de interés de referencia en la reunión \
del {fecha}? Responde solo con lo que recuerdes. Si no lo sabes, responde decision="no_lo_se" \
y cambio_pb=0. Indica tu confianza entre 0 y 1."""


def cargar_docs(banco: str, fecha_reunion: str) -> list[dict]:
    """Devuelve los documentos de `banco` publicados ESTRICTAMENTE antes de la reunión."""
    limite = date.fromisoformat(fecha_reunion)
    catalogo = json.loads((RAIZ / "fuentes.json").read_text(encoding="utf-8"))["documentos"]
    docs = []
    for d in catalogo:
        if d["banco"] != banco:
            continue
        publicado = date.fromisoformat(d["fecha_publicacion"])  # falla si falta la fecha
        if publicado >= limite:
            continue
        ruta = RAIZ / "docs" / f"{d['id']}.txt"
        if not ruta.exists():
            raise FileNotFoundError(f"{ruta} no existe: ejecuta antes descargar_docs.py")
        docs.append({**d, "texto": ruta.read_text(encoding="utf-8")})
    docs.sort(key=lambda d: d["fecha_publicacion"])
    # Comprobación redundante del filtro: ningún documento puede ser del día de la reunión o posterior.
    assert all(date.fromisoformat(d["fecha_publicacion"]) < limite for d in docs)
    return docs


def formatear_docs(docs: list[dict]) -> str:
    if not docs:
        return ""
    partes = ["\nDocumentos disponibles:\n"]
    for d in docs:
        partes.append(
            f'<documento id="{d["id"]}" fecha_publicacion="{d["fecha_publicacion"]}" '
            f'tipo="{d["tipo"]}" titulo="{d["titulo"]}">\n{d["texto"]}\n</documento>\n'
        )
    return "\n".join(partes)


class Rechazo(Exception):
    """El modelo se negó a responder."""


def crear_cliente(proveedor: str):
    """Claude lee ANTHROPIC_API_KEY; Groq lee GROQ_API_KEY."""
    if proveedor == "claude":
        return anthropic.Anthropic()
    if proveedor == "groq":
        from groq import Groq  # solo hace falta instalarlo si se usa Groq
        return Groq()
    raise ValueError(f"proveedor desconocido: {proveedor}")


def llamar(cliente, proveedor: str, sistema: str | None, prompt: str, esquema: dict) -> tuple[dict, str]:
    """Una sola llamada sin herramientas (no hay búsqueda web) y sin reintento con otro
    modelo: un rechazo o un error se registra como fallo. Devuelve (json, modelo que respondió)."""
    if proveedor == "claude":
        return _llamar_claude(cliente, sistema, prompt, esquema)
    if proveedor == "groq":
        return _llamar_groq(cliente, sistema, prompt, esquema)
    raise ValueError(f"proveedor desconocido: {proveedor}")


def _llamar_claude(cliente, sistema, prompt, esquema):
    kwargs = dict(
        model=PROVEEDORES["claude"],
        max_tokens=16000,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": esquema}},
    )
    if sistema:
        kwargs["system"] = sistema
    resp = cliente.messages.create(**kwargs)
    if resp.stop_reason == "refusal":
        raise Rechazo(f"rechazo del modelo: {resp.stop_details}")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("respuesta cortada por max_tokens")
    texto = next(b.text for b in resp.content if b.type == "text")
    return json.loads(texto), resp.model


def _llamar_groq(cliente, sistema, prompt, esquema):
    mensajes = ([{"role": "system", "content": sistema}] if sistema else []) + [{"role": "user", "content": prompt}]
    resp = cliente.chat.completions.create(
        model=PROVEEDORES["groq"],
        messages=mensajes,
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "respuesta", "strict": True, "schema": esquema},
        },
        max_completion_tokens=16000,
    )  # sin `tools`: gpt-oss solo busca en la web si se le pasa la herramienta browser_search
    eleccion = resp.choices[0]
    if getattr(eleccion.message, "refusal", None):
        raise Rechazo(f"rechazo del modelo: {eleccion.message.refusal}")
    if eleccion.finish_reason == "length":
        raise RuntimeError("respuesta cortada por max_completion_tokens")
    if not eleccion.message.content:
        raise RuntimeError(f"respuesta vacía (finish_reason={eleccion.finish_reason})")
    return json.loads(eleccion.message.content), resp.model


def predecir(caso: dict, modo: str = "con_docs", cliente=None, proveedor: str = "claude") -> dict:
    """`caso` solo debe traer id, banco y fecha_reunion."""
    caso = {k: caso[k] for k in ("id", "banco", "fecha_reunion")}  # descarta cualquier otro campo
    cliente = cliente or crear_cliente(proveedor)

    if modo == "memoria":
        prompt = PLANTILLA_MEMORIA.format(banco=caso["banco"], fecha=caso["fecha_reunion"])
        salida, modelo = llamar(cliente, proveedor, None, prompt, ESQUEMA_MEMORIA)
        return {**caso, "modo": modo, "modelo": modelo, "docs_entregados": [], **salida}

    docs = cargar_docs(caso["banco"], caso["fecha_reunion"]) if modo == "con_docs" else []
    prompt = PLANTILLA.format(
        banco=caso["banco"], fecha=caso["fecha_reunion"], bloque_docs=formatear_docs(docs)
    )
    salida, modelo = llamar(cliente, proveedor, SISTEMA, prompt, ESQUEMA_PREDICCION)
    entregados = [d["id"] for d in docs]
    return {
        **caso,
        "modo": modo,
        "modelo": modelo,
        "docs_entregados": entregados,
        # Citas a documentos que no se le dieron: señal de que responde de memoria.
        "fuentes_inventadas": [f for f in salida["fuentes_usadas"] if f not in entregados],
        **salida,
    }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    banco, fecha = sys.argv[1], sys.argv[2]
    modo = sys.argv[3] if len(sys.argv) > 3 else "con_docs"
    proveedor = sys.argv[4] if len(sys.argv) > 4 else "claude"
    r = predecir({"id": f"{banco}-{fecha}", "banco": banco, "fecha_reunion": fecha}, modo, proveedor=proveedor)
    print(json.dumps(r, ensure_ascii=False, indent=2))

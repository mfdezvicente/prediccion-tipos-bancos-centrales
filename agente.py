"""Agente predictor de decisiones de tipos (versión básica, "antes").

- Llama al modelo SIN herramientas (ni búsqueda web ni fetch). Proveedores:
    claude       API de Anthropic (ANTHROPIC_API_KEY)
    groq         API de Groq (GROQ_API_KEY)
    claude_code  CLI de Claude Code (`claude -p`) con la suscripción de Claude
- Solo recibe documentos del banco del caso con fecha_publicacion < fecha_reunion.
- Nunca lee casos.json: recibe solo {id, banco, fecha_reunion}.

Modos:
  con_docs  predicción con los documentos filtrados por fecha
  sin_docs  el mismo prompt, sin documentos (¿acierta sin pruebas?)
  memoria   pregunta directa por la decisión (¿la recuerda?)

Uso suelto:  python agente.py BCE 2024-06-06 [con_docs|sin_docs|memoria] [claude|groq|claude_code] [v1|v2]
Comprobar el aislamiento de Claude Code:  python agente.py --comprobar-claude-code
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

import anthropic

RAIZ = Path(__file__).parent
# Modelo que se evalúa con cada proveedor.
PROVEEDORES = {
    "claude": "claude-opus-5-5",
    "groq": "openai/gpt-oss-120b",
    "claude_code": "claude-opus-5-5",
}
DECISIONES = ["subida", "bajada", "mantener"]

# Precio de la API de Anthropic por millón de tokens (entrada, salida), para estimar el coste.
# Con Claude Code se usa la estimación que da la propia CLI (total_cost_usd); con la
# suscripción no se paga por llamada, así que es el coste equivalente en la API.
PRECIOS_USD_POR_MILLON = {"claude-opus-5-5": (4.00, 20.00)}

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


# ---------------------------------------------------------------------------
# Versión v2 ("después"). Cambios generales, no pensados para ningún caso concreto:
#   1. análisis guiado en cinco pasos antes de decidir;
#   2. probabilidad de cada opción (la decisión es la más probable);
#   3. solo los documentos recientes (como máximo 4, de los últimos 120 días), del más nuevo al más antiguo.
# La v1 (arriba) se mantiene intacta para comparar.
# ---------------------------------------------------------------------------
VERSIONES = ["v1", "v2"]
DOCS_V2 = 4  # comunicado + acta de las dos últimas reuniones
VENTANA_DIAS_V2 = 120  # solo documentos de los últimos ~4 meses

ESQUEMA_V2 = {
    "type": "object",
    "properties": {
        "analisis": {
            "type": "object",
            "properties": {k: {"type": "string"} for k in (
                "nivel_actual", "orientacion", "opiniones_comite", "expectativas_mercado", "datos_pendientes")},
            "required": ["nivel_actual", "orientacion", "opiniones_comite", "expectativas_mercado", "datos_pendientes"],
            "additionalProperties": False,
        },
        "probabilidades": {
            "type": "object",
            "properties": {k: {"type": "number"} for k in DECISIONES},
            "required": DECISIONES,
            "additionalProperties": False,
        },
        "tamano_pb_si_cambia": {"type": "integer"},
        "razonamiento": {"type": "string"},
        "fuentes_usadas": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["analisis", "probabilidades", "tamano_pb_si_cambia", "razonamiento", "fuentes_usadas"],
    "additionalProperties": False,
}

SISTEMA_V2 = (
    "Eres un analista de política monetaria. Te pedirán predecir la decisión de tipos de un banco "
    "central en una reunión concreta. Básate en los documentos que se te entregan; si no hay "
    "documentos, en tu conocimiento general. No des por conocidos datos posteriores al documento "
    "más reciente. Responde en español."
)

PLANTILLA_V2 = """Banco central: {banco}
Fecha de la reunión que hay que predecir: {fecha}
{nota_docs}

Antes de decidir, analiza por este orden:
1. nivel_actual: nivel actual del tipo de referencia y cuál fue la última decisión.
2. orientacion: qué dijo el banco en su último comunicado sobre los próximos pasos.
3. opiniones_comite: cómo se repartían las opiniones en la última reunión (votos en contra, \
miembros que preferían otra decisión, condiciones que pusieron para moverse).
4. expectativas_mercado: qué esperaban los mercados y los analistas para esta reunión, según los documentos.
5. datos_pendientes: qué información se conocerá entre el documento más reciente y la reunión, \
y cómo podría cambiar la decisión.

Después indica la probabilidad de cada opción (subida, mantener, bajada; deben sumar 1), el tamaño \
en puntos básicos del cambio si el banco mueve los tipos (por ejemplo 25 o 50), un razonamiento \
breve y la lista de identificadores de los documentos que hayas usado (vacía si no has usado ninguno).
{bloque_docs}"""


def docs_v2(docs: list[dict], fecha_reunion: str) -> list[dict]:
    """Como máximo DOCS_V2 documentos publicados en los VENTANA_DIAS_V2 días anteriores a la
    reunión, del más nuevo al más antiguo. La ventana evita colar documentos de hace años
    cuando el corpus no tiene las reuniones intermedias."""
    limite = date.fromisoformat(fecha_reunion)
    recientes = [d for d in docs if (limite - date.fromisoformat(d["fecha_publicacion"])).days <= VENTANA_DIAS_V2]
    return sorted(recientes, key=lambda d: d["fecha_publicacion"], reverse=True)[:DOCS_V2]


def nota_docs_v2(docs: list[dict], fecha_reunion: str) -> str:
    if not docs:
        return "No tienes documentos: usa tu conocimiento general."
    ultimo = docs[0]["fecha_publicacion"]
    dias = (date.fromisoformat(fecha_reunion) - date.fromisoformat(ultimo)).days
    return (f"Documentos: los publicados en los {VENTANA_DIAS_V2} días anteriores a la reunión (como máximo "
            f"{DOCS_V2}), del más reciente al más antiguo. El más reciente se publicó el {ultimo}, "
            f"{dias} días antes de la reunión.")


def decision_de_probabilidades(salida: dict) -> dict:
    """Normaliza las probabilidades y deriva decisión, cambio en pb y confianza (la más probable)."""
    p = {k: max(0.0, float(salida["probabilidades"][k])) for k in DECISIONES}
    total = sum(p.values()) or 1.0
    p = {k: round(v / total, 4) for k, v in p.items()}
    decision = max(DECISIONES, key=lambda k: p[k])
    tamano = abs(int(salida["tamano_pb_si_cambia"])) or 25
    cambio = {"subida": tamano, "bajada": -tamano, "mantener": 0}[decision]
    return {"decision": decision, "cambio_pb": cambio, "confianza": p[decision], "probabilidades": p}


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
    if proveedor == "claude_code":
        ruta = shutil.which("claude")
        if not ruta:
            raise RuntimeError("no se encuentra la CLI `claude`: instala Claude Code e inicia sesión")
        return ruta
    raise ValueError(f"proveedor desconocido: {proveedor}")


def llamar(cliente, proveedor: str, sistema: str | None, prompt: str, esquema: dict, anexo: str = "") -> tuple[dict, str]:
    """Una sola llamada sin herramientas (no hay búsqueda web) y sin reintento con otro
    modelo: un rechazo o un error se registra como fallo. Devuelve (json, modelo que respondió, uso).
    `anexo` son los documentos; en las APIs va justo detrás del prompt (mismo texto que antes)."""
    if proveedor == "claude":
        return _llamar_claude(cliente, sistema, prompt + anexo, esquema)
    if proveedor == "groq":
        return _llamar_groq(cliente, sistema, prompt + anexo, esquema)
    if proveedor == "claude_code":
        return _llamar_claude_code(cliente, sistema, prompt, esquema, anexo)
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
    u = resp.usage
    entrada, salida_t = u.input_tokens, u.output_tokens
    precio = PRECIOS_USD_POR_MILLON.get(PROVEEDORES["claude"])
    uso = {"tokens_entrada": entrada, "tokens_salida": salida_t,
           "coste_usd": round((entrada * precio[0] + salida_t * precio[1]) / 1e6, 4) if precio else None,
           "coste_fuente": "tokens x precio de la API"}
    return json.loads(texto), resp.model, uso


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
    u = getattr(resp, "usage", None)
    uso = {"tokens_entrada": getattr(u, "prompt_tokens", None), "tokens_salida": getattr(u, "completion_tokens", None),
           "coste_usd": None, "coste_fuente": "no calculado (plan gratuito de Groq)"}
    return json.loads(eleccion.message.content), resp.model, uso


# Claude Code añade su propio prompt de sistema si no se sustituye; en el modo memoria
# (que en las APIs va sin prompt de sistema) se usa este, mínimo y neutro.
SISTEMA_MINIMO_CLAUDE_CODE = "Responde en español."


def _llamar_claude_code(ruta_claude, sistema, prompt, esquema, anexo):
    """`claude -p` aislado: prompt de sistema sustituido, sin herramientas ni MCP, sin
    CLAUDE.md ni avisos del sistema, sin guardar la sesión y en una carpeta vacía.
    El prompt va como argumento y los documentos por la entrada estándar.
    Diferencias con la API: Claude Code añade datos del entorno (carpeta, sistema
    operativo) y no se fija el nivel de esfuerzo."""
    with tempfile.TemporaryDirectory(prefix="agente_") as carpeta:
        cmd, env = _comando_claude_code(ruta_claude, carpeta, sistema, prompt)
        cmd += ["--output-format", "json", "--json-schema", json.dumps(esquema)]
        r = subprocess.run(cmd, input=anexo, capture_output=True, text=True, encoding="utf-8",
                           env=env, cwd=carpeta, timeout=900)
    if r.returncode != 0 and not r.stdout.strip():
        raise RuntimeError(f"claude terminó con código {r.returncode}: {r.stderr.strip()[:500]}")
    datos = json.loads(r.stdout)
    if datos.get("is_error"):
        raise RuntimeError(f"Claude Code devolvió un error: {str(datos.get('result'))[:500]}")
    if datos.get("stop_reason") == "refusal":
        raise Rechazo(f"rechazo del modelo: {str(datos.get('result'))[:300]}")
    salida = datos.get("structured_output")
    if salida is None:
        raise RuntimeError("Claude Code no devolvió una respuesta que cumpla el esquema")
    modelos = list((datos.get("modelUsage") or {}).keys())
    u = datos.get("usage") or {}
    uso = {"tokens_entrada": sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
           "tokens_salida": u.get("output_tokens"),
           "coste_usd": datos.get("total_cost_usd"),
           "coste_fuente": "estimación de Claude Code (equivalente en la API; con suscripción no se cobra por llamada)",
           # Por modelo: la respuesta la da Opus; Claude Code usa Haiku para una tarea auxiliar
           # (lee la entrada y escribe ~30 tokens). Los documentos suelen llegar a Opus por la
           # caché: escritura (cara) la primera vez y lectura (barata) si se repiten en 1 hora.
           "por_modelo": {m: {"tokens_entrada": v.get("inputTokens"),
                              "tokens_cache_escritura": v.get("cacheCreationInputTokens"),
                              "tokens_cache_lectura": v.get("cacheReadInputTokens"),
                              "tokens_salida": v.get("outputTokens"), "coste_usd": v.get("costUSD")}
                          for m, v in (datos.get("modelUsage") or {}).items()}}
    return salida, (", ".join(modelos) or PROVEEDORES["claude_code"]) + " (Claude Code)", uso


def _comando_claude_code(ruta_claude, carpeta, sistema, prompt):
    """Opciones de aislamiento comunes a la predicción y a la comprobación."""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
    env["CLAUDE_CODE_DISABLE_ATTACHMENTS"] = "1"
    archivo_sistema = Path(carpeta) / "sistema.txt"
    archivo_sistema.write_text(sistema or SISTEMA_MINIMO_CLAUDE_CODE, encoding="utf-8")
    cmd = [
        ruta_claude, "-p", prompt,
        "--system-prompt-file", str(archivo_sistema),
        "--tools", "",
        "--disallowedTools", "mcp__*",
        "--strict-mcp-config",
        "--model", PROVEEDORES["claude_code"],
        "--no-session-persistence",
    ]
    return cmd, env


def comprobar_claude_code():
    """Llamada mínima con el mismo aislamiento; muestra qué herramientas y modelo ve la sesión."""
    ruta = crear_cliente("claude_code")
    with tempfile.TemporaryDirectory(prefix="agente_") as carpeta:
        cmd, env = _comando_claude_code(ruta, carpeta, None, "Di solo: hola")
        cmd += ["--output-format", "stream-json", "--verbose"]
        r = subprocess.run(cmd, input="", capture_output=True, text=True, encoding="utf-8",
                           env=env, cwd=carpeta, timeout=300)
    eventos = [json.loads(l) for l in r.stdout.splitlines() if l.strip().startswith("{")]
    inicio = next((e for e in eventos if e.get("type") == "system" and e.get("subtype") == "init"), None)
    final = next((e for e in eventos if e.get("type") == "result"), {})
    if not inicio:
        print("No se pudo leer el arranque de la sesión.", r.stderr.strip()[:500])
        return
    herramientas = inicio.get("tools", [])
    print("modelo:          ", inicio.get("model"))
    print("herramientas:    ", herramientas or "ninguna")
    print("servidores MCP:  ", inicio.get("mcp_servers") or "ninguno")
    print("respuesta:       ", str(final.get("result"))[:80])
    print("autenticación:   ", inicio.get("apiKeySource"))
    print()
    if herramientas:
        print("ATENCIÓN: la sesión tiene herramientas; no la uses para evaluar.")
    else:
        print("OK: sin herramientas.")


def predecir(caso: dict, modo: str = "con_docs", cliente=None, proveedor: str = "claude",
             version: str = "v1") -> dict:
    """`caso` solo debe traer id, banco y fecha_reunion. `version` solo afecta a con_docs y sin_docs."""
    caso = {k: caso[k] for k in ("id", "banco", "fecha_reunion")}  # descarta cualquier otro campo
    cliente = cliente or crear_cliente(proveedor)

    if modo == "memoria":
        prompt = PLANTILLA_MEMORIA.format(banco=caso["banco"], fecha=caso["fecha_reunion"])
        salida, modelo, uso = llamar(cliente, proveedor, None, prompt, ESQUEMA_MEMORIA)
        return {**caso, "modo": modo, "version": version, "modelo": modelo, "docs_entregados": [], "uso": uso, **salida}

    docs = cargar_docs(caso["banco"], caso["fecha_reunion"]) if modo == "con_docs" else []
    if version == "v2":
        docs = docs_v2(docs, caso["fecha_reunion"])
        prompt = PLANTILLA_V2.format(banco=caso["banco"], fecha=caso["fecha_reunion"],
                                     nota_docs=nota_docs_v2(docs, caso["fecha_reunion"]), bloque_docs="")
        salida, modelo, uso = llamar(cliente, proveedor, SISTEMA_V2, prompt, ESQUEMA_V2, anexo=formatear_docs(docs))
        salida = {**salida, **decision_de_probabilidades(salida)}
    else:
        prompt = PLANTILLA.format(banco=caso["banco"], fecha=caso["fecha_reunion"], bloque_docs="")
        salida, modelo, uso = llamar(cliente, proveedor, SISTEMA, prompt, ESQUEMA_PREDICCION, anexo=formatear_docs(docs))
    entregados = [d["id"] for d in docs]
    return {
        **caso,
        "modo": modo,
        "version": version,
        "modelo": modelo,
        "docs_entregados": entregados,
        "uso": uso,
        # Citas a documentos que no se le dieron: señal de que responde de memoria.
        "fuentes_inventadas": [f for f in salida["fuentes_usadas"] if f not in entregados],
        **salida,
    }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--comprobar-claude-code"]:
        comprobar_claude_code()
        sys.exit(0)
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    banco, fecha = sys.argv[1], sys.argv[2]
    modo = sys.argv[3] if len(sys.argv) > 3 else "con_docs"
    proveedor = sys.argv[4] if len(sys.argv) > 4 else "claude"
    version = sys.argv[5] if len(sys.argv) > 5 else "v1"
    r = predecir({"id": f"{banco}-{fecha}", "banco": banco, "fecha_reunion": fecha}, modo,
                 proveedor=proveedor, version=version)
    print(json.dumps(r, ensure_ascii=False, indent=2))

"""Evalúa agente.py contra casos.json y genera la tabla de resultados.

Por defecto ejecuta los tres modos:
  con_docs  predicción con documentos anteriores a la reunión
  sin_docs  mismo prompt sin documentos
  memoria   pregunta directa: ¿recuerda la decisión?

Uso:
  python evaluar.py
  python evaluar.py --proveedor groq          (Groq, modelo openai/gpt-oss-120b)
  python evaluar.py --modos con_docs,sin_docs --casos BCE-2024-06-06
Salida: tabla en pantalla y en resultados/<fecha_hora>-<proveedor>.md (+ .json con todo el detalle).
"""
import argparse
import calendar
import json
import sys
from datetime import date, datetime
from pathlib import Path

import agente

RAIZ = Path(__file__).parent
MODOS = ["con_docs", "sin_docs", "memoria"]


def ultimo_dia_mes(aaaa_mm):
    a, m = map(int, aaaa_mm.split("-"))
    return date(a, m, calendar.monthrange(a, m)[1])


def fmt_decision(decision, pb):
    return f"{decision} {pb:+d} pb" if decision in ("subida", "bajada") else decision


def calificar(real, pred):
    if pred["decision"] != real["decision"]:
        return "✗"
    return "✓ exacto" if pred["cambio_pb"] == real["cambio_pb"] else "✓ solo dirección"


def fmt_fuentes(r):
    if r["modo"] == "memoria":
        return "n/a (pregunta directa)"
    usadas = r.get("fuentes_usadas") or []
    if not usadas:
        return "ninguna"
    inventadas = set(r.get("fuentes_inventadas", []))
    return ", ".join(f"{f} (¡no entregado!)" if f in inventadas else f for f in usadas)


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows no imprime ✓/✗ en cp1252
    ap = argparse.ArgumentParser()
    ap.add_argument("--proveedor", default="claude", choices=sorted(agente.PROVEEDORES))
    ap.add_argument("--modos", default=",".join(MODOS))
    ap.add_argument("--casos", default="", help="ids separados por comas (por defecto, todos)")
    args = ap.parse_args()
    modos = args.modos.split(",")
    datos = json.loads((RAIZ / "casos.json").read_text(encoding="utf-8"))
    modelo = agente.PROVEEDORES[args.proveedor]
    casos = datos["casos"]
    corte = datos["cortes_modelo"].get(modelo)
    if corte is None:
        sys.exit(f"casos.json no tiene la fecha de corte de {modelo}: añádela en cortes_modelo.")
    fin_corte = ultimo_dia_mes(corte["mes_corte"])
    if args.casos:
        casos = [c for c in casos if c["id"] in args.casos.split(",")]

    cliente = agente.crear_cliente(args.proveedor)
    filas, detalle = [], []
    for modo in modos:
        for caso in casos:
            publico = {k: caso[k] for k in ("id", "banco", "fecha_reunion")}  # sin la respuesta
            real = caso["real"]
            print(f"… {modo:9s} {caso['id']}", flush=True)
            try:
                r = agente.predecir(publico, modo, cliente, args.proveedor)
                pred = fmt_decision(r["decision"], r["cambio_pb"]) + f" (conf. {r['confianza']:.2f})"
                acierto = calificar(real, r)
                fuentes = fmt_fuentes(r)
            except Exception as e:  # un fallo cuenta como no acierto y no detiene el resto
                tipo = "rechazo" if isinstance(e, agente.Rechazo) else "error"
                r = {**publico, "modo": modo, "fallo": tipo, "error": repr(e)}
                pred, acierto, fuentes = f"FALLO ({tipo}): {e}", f"✗ fallo ({tipo})", "—"
            periodo = "antes del corte" if date.fromisoformat(caso["fecha_reunion"]) <= fin_corte else "después del corte"
            r["real"] = real
            r["acierto"] = acierto
            r["periodo"] = periodo
            detalle.append(r)
            filas.append([caso["id"], periodo, modo, fmt_decision(real["decision"], real["cambio_pb"]), pred, acierto, fuentes])

    cab = ["caso", "vs. corte del modelo", "modo", "real", "predicción", "acierto", "fuentes usadas"]
    lineas = ["| " + " | ".join(cab) + " |", "|" + "---|" * len(cab)]
    lineas += ["| " + " | ".join(str(c).replace("|", "/") for c in f) + " |" for f in filas]

    lineas.append("")
    lineas.append("| modo | casos | aciertos de dirección | aciertos exactos |")
    lineas.append("|---|---|---|---|")
    for modo in modos:
        for periodo in ("antes del corte", "después del corte"):
            rs = [r for r in detalle if r["modo"] == modo and r["periodo"] == periodo]
            if not rs:
                continue
            dir_ok = sum(r["acierto"].startswith("✓") for r in rs)
            exacto = sum(r["acierto"] == "✓ exacto" for r in rs)
            lineas.append(f"| {modo} | {periodo} | {dir_ok}/{len(rs)} | {exacto}/{len(rs)} |")

    tabla = "\n".join(lineas)
    print("\n" + tabla)

    salida = RAIZ / "resultados"
    salida.mkdir(exist_ok=True)
    sello = datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{args.proveedor}"
    cabecera = (
        f"# Evaluación {sello} · modelo {modelo} · versión básica (antes)\n\n"
        f"Corte de conocimiento del modelo: {corte['mes_corte']} (hasta el {fin_corte}). Fuente: {corte['fuente']}\n\n"
    )
    (salida / f"{sello}.md").write_text(cabecera + tabla + "\n", encoding="utf-8")
    (salida / f"{sello}.json").write_text(json.dumps(detalle, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nGuardado en resultados/{sello}.md y .json")


if __name__ == "__main__":
    main()

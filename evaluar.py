"""Evalúa agente.py contra casos.json y genera la tabla de resultados.

Por defecto ejecuta los tres modos:
  con_docs  predicción con documentos anteriores a la reunión
  sin_docs  mismo prompt sin documentos
  memoria   pregunta directa: ¿recuerda la decisión?

Uso:
  python evaluar.py
  python evaluar.py --proveedor groq          (Groq, modelo openai/gpt-oss-120b)
  python evaluar.py --modos con_docs,sin_docs --casos BCE-2024-06-06
  python evaluar.py --proveedor claude_code --periodo despues   (solo casos posteriores al corte)
  python evaluar.py --proveedor claude_code --version v2 --modos con_docs --repeticiones 3
  python evaluar.py --proveedor claude_code --pendientes        (predice los casos aún sin decidir)
Salida: tabla en pantalla y en resultados/<fecha_hora>-<proveedor>-<versión>.md (+ .json con todo el detalle).
"""
import argparse
import calendar
import json
import sys
import time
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


def fmt_duracion(seg):
    m, s = divmod(int(round(seg)), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


def tabla_coste_tiempo(detalle, modos):
    """Tiempo, tokens y coste por modo (los fallos cuentan en el tiempo, no en tokens ni coste)."""
    filas = ["", "| modo | llamadas | tiempo total | tiempo medio | tokens de entrada | tokens de salida | coste estimado (USD) |",
             "|---|---|---|---|---|---|---|"]
    def fila(nombre, rs):
        seg = sum(r["segundos"] for r in rs)
        usos = [r.get("uso") or {} for r in rs]
        ent = sum(u.get("tokens_entrada") or 0 for u in usos)
        sal = sum(u.get("tokens_salida") or 0 for u in usos)
        costes = [u["coste_usd"] for u in usos if u.get("coste_usd") is not None]
        coste = f"{sum(costes):.2f}" if costes else "—"
        return f"| {nombre} | {len(rs)} | {fmt_duracion(seg)} | {fmt_duracion(seg / len(rs))} | {ent:,} | {sal:,} | {coste} |"
    for modo in modos:
        rs = [r for r in detalle if r["modo"] == modo]
        if rs:
            filas.append(fila(modo, rs))
    filas.append(fila("**total**", detalle))
    fuentes = {(r.get("uso") or {}).get("coste_fuente") for r in detalle} - {None}
    if fuentes:
        filas += ["", "Coste: " + "; ".join(sorted(fuentes)) + "."]
    return filas


def probabilidades(r):
    """Probabilidades de la predicción. v2 las da; en v1 se aproxima: la confianza para la opción
    elegida y el resto repartido a partes iguales entre las otras dos."""
    if r.get("probabilidades"):
        return r["probabilidades"], False
    p = max(0.0, min(1.0, float(r["confianza"])))
    resto = (1 - p) / 2
    return {k: (p if k == r["decision"] else resto) for k in agente.DECISIONES}, True


def brier(r, real):
    """Puntuación de Brier multiclase: suma de (p - acierto)^2 en las tres opciones. 0 = perfecta, 2 = la peor."""
    p, _ = probabilidades(r)
    return round(sum((p[k] - (1.0 if k == real["decision"] else 0.0)) ** 2 for k in agente.DECISIONES), 4)


ETIQUETA_VERSION = {"v1": "v1 (antes)", "v2": "v2 (después)"}


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows no imprime ✓/✗ en cp1252
    ap = argparse.ArgumentParser()
    ap.add_argument("--proveedor", default="claude", choices=sorted(agente.PROVEEDORES))
    ap.add_argument("--version", default="v1", choices=agente.VERSIONES, help="versión del agente")
    ap.add_argument("--modos", default=",".join(MODOS))
    ap.add_argument("--casos", default="", help="ids separados por comas (por defecto, todos)")
    ap.add_argument("--periodo", default="todos", choices=["todos", "antes", "despues"],
                    help="solo los casos anteriores o posteriores al corte del modelo elegido")
    ap.add_argument("--repeticiones", type=int, default=1, help="veces que se repite cada llamada")
    ap.add_argument("--pendientes", action="store_true",
                    help="solo los casos aún sin decidir (real: null); sin esta opción se excluyen")
    args = ap.parse_args()
    modos = args.modos.split(",")
    datos = json.loads((RAIZ / "casos.json").read_text(encoding="utf-8"))
    modelo = agente.PROVEEDORES[args.proveedor]
    casos = [c for c in datos["casos"] if (c.get("real") is None) == args.pendientes]
    corte = datos["cortes_modelo"].get(modelo)
    if corte is None:
        sys.exit(f"casos.json no tiene la fecha de corte de {modelo}: añádela en cortes_modelo.")
    fin_corte = ultimo_dia_mes(corte["mes_corte"])
    if args.casos:
        casos = [c for c in casos if c["id"] in args.casos.split(",")]
    if args.periodo != "todos":
        despues = lambda c: date.fromisoformat(c["fecha_reunion"]) > fin_corte
        casos = [c for c in casos if despues(c) == (args.periodo == "despues")]
    if not casos:
        sys.exit("Ningún caso cumple los filtros.")

    cliente = agente.crear_cliente(args.proveedor)
    reps = max(1, args.repeticiones)
    filas, detalle = [], []
    for rep in range(1, reps + 1):
        for modo in modos:
            for caso in casos:
                publico = {k: caso[k] for k in ("id", "banco", "fecha_reunion")}  # sin la respuesta
                real = caso.get("real")
                etiqueta_rep = f"rep {rep} " if reps > 1 else ""
                print(f"… {etiqueta_rep}{modo:9s} {caso['id']}", flush=True)
                inicio = time.monotonic()
                try:
                    r = agente.predecir(publico, modo, cliente, args.proveedor, args.version)
                    pred = fmt_decision(r["decision"], r["cambio_pb"]) + f" (conf. {r['confianza']:.2f})"
                    if real is None:
                        acierto = "pendiente"
                    else:
                        acierto = calificar(real, r)
                        if r["decision"] in agente.DECISIONES:
                            r["brier"] = brier(r, real)
                            r["brier_aproximado"] = probabilidades(r)[1]
                    fuentes = fmt_fuentes(r)
                except Exception as e:  # un fallo cuenta como no acierto y no detiene el resto
                    tipo = "rechazo" if isinstance(e, agente.Rechazo) else "error"
                    r = {**publico, "modo": modo, "version": args.version, "fallo": tipo, "error": repr(e)}
                    pred, acierto, fuentes = f"FALLO ({tipo}): {e}", f"✗ fallo ({tipo})", "—"
                periodo = "antes del corte" if date.fromisoformat(caso["fecha_reunion"]) <= fin_corte else "después del corte"
                r.update(segundos=round(time.monotonic() - inicio, 1), real=real, acierto=acierto,
                         periodo=periodo, repeticion=rep)
                detalle.append(r)
                real_txt = fmt_decision(real["decision"], real["cambio_pb"]) if real else "pendiente"
                filas.append(([str(rep)] if reps > 1 else []) + [caso["id"], periodo, modo, real_txt, pred, acierto, fuentes])

    cab = (["rep"] if reps > 1 else []) + ["caso", "vs. corte del modelo", "modo", "real", "predicción", "acierto", "fuentes usadas"]
    lineas = ["| " + " | ".join(cab) + " |", "|" + "---|" * len(cab)]
    lineas += ["| " + " | ".join(str(c).replace("|", "/") for c in f) + " |" for f in filas]

    if not args.pendientes:
        lineas.append("")
        lineas.append("| modo | casos | predicciones | aciertos de dirección | aciertos exactos | Brier medio (0 = perfecto, 2 = peor) |")
        lineas.append("|---|---|---|---|---|---|")
        for modo in modos:
            for periodo in ("antes del corte", "después del corte"):
                rs = [r for r in detalle if r["modo"] == modo and r["periodo"] == periodo]
                if not rs:
                    continue
                dir_ok = sum(r["acierto"].startswith("✓") for r in rs)
                exacto = sum(r["acierto"] == "✓ exacto" for r in rs)
                bs = [r["brier"] for r in rs if "brier" in r]
                aprox = any(r.get("brier_aproximado") for r in rs)
                b_txt = (f"{sum(bs) / len(bs):.3f}" + (" (aprox.)" if aprox else "")) if bs else "—"
                lineas.append(f"| {modo} | {periodo} | {len(rs)} | {dir_ok}/{len(rs)} | {exacto}/{len(rs)} | {b_txt} |")
        if any(r.get("brier_aproximado") for r in detalle):
            lineas.append("")
            lineas.append("Brier (aprox.): la v1 solo da la confianza de la opción elegida; el resto se reparte a partes iguales.")

    if reps > 1:
        lineas += ["", "| caso | modo | aciertos | predicciones obtenidas |", "|---|---|---|---|"]
        for modo in modos:
            for caso in casos:
                rs = [r for r in detalle if r["modo"] == modo and r["id"] == caso["id"]]
                ok = sum(r["acierto"].startswith("✓") for r in rs)
                preds = [fmt_decision(r["decision"], r["cambio_pb"]) if "decision" in r else "fallo" for r in rs]
                resumen = ", ".join(f"{x} ×{preds.count(x)}" for x in dict.fromkeys(preds))
                ok_txt = f"{ok}/{len(rs)}" if caso.get("real") else "pendiente"
                lineas.append(f"| {caso['id']} | {modo} | {ok_txt} | {resumen} |")

    lineas += tabla_coste_tiempo(detalle, modos)
    tabla = "\n".join(lineas)
    print("\n" + tabla)

    salida = RAIZ / "resultados"
    salida.mkdir(exist_ok=True)
    sello = (datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{args.proveedor}-{args.version}"
             + ("-pendientes" if args.pendientes else ""))
    cabecera = (
        f"# Evaluación {sello} · modelo {modelo} · agente {ETIQUETA_VERSION[args.version]}"
        + (f" · {reps} repeticiones" if reps > 1 else "") + "\n\n"
        + f"Corte de conocimiento del modelo: {corte['mes_corte']} (hasta el {fin_corte}). Fuente: {corte['fuente']}\n\n"
        + (f"Predicción hecha el {date.today()}, antes de las reuniones.\n\n" if args.pendientes else "")
    )
    (salida / f"{sello}.md").write_text(cabecera + tabla + "\n", encoding="utf-8")
    (salida / f"{sello}.json").write_text(json.dumps(detalle, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nGuardado en resultados/{sello}.md y .json")


if __name__ == "__main__":
    main()

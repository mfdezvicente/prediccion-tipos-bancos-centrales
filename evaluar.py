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
  python evaluar.py --reintentar-fallos resultados/<archivo>.json  (repite solo las llamadas fallidas)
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


def una_llamada(caso, modo, rep, cliente, proveedor, version, fin_corte):
    """Ejecuta una predicción y devuelve el registro completo (un fallo cuenta como no acierto)."""
    publico = {k: caso[k] for k in ("id", "banco", "fecha_reunion")}  # sin la respuesta
    real = caso.get("real")
    inicio = time.monotonic()
    try:
        r = agente.predecir(publico, modo, cliente, proveedor, version)
        if real is None:
            acierto = "pendiente"
        else:
            acierto = calificar(real, r)
            if r["decision"] in agente.DECISIONES:
                r["brier"] = brier(r, real)
                r["brier_aproximado"] = probabilidades(r)[1]
    except Exception as e:
        tipo = "rechazo" if isinstance(e, agente.Rechazo) else "error"
        r = {**publico, "modo": modo, "version": version, "fallo": tipo, "error": repr(e)}
        acierto = f"✗ fallo ({tipo})"
    periodo = "antes del corte" if date.fromisoformat(caso["fecha_reunion"]) <= fin_corte else "después del corte"
    r.update(segundos=round(time.monotonic() - inicio, 1), real=real, acierto=acierto,
             periodo=periodo, repeticion=rep)
    return r


def fila_detalle(r, reps):
    real = r.get("real")
    real_txt = fmt_decision(real["decision"], real["cambio_pb"]) if real else "pendiente"
    if "fallo" in r:
        pred, fuentes = f"FALLO ({r['fallo']}): {r['error']}", "—"
    else:
        pred, fuentes = fmt_decision(r["decision"], r["cambio_pb"]) + f" (conf. {r['confianza']:.2f})", fmt_fuentes(r)
    return ([str(r["repeticion"])] if reps > 1 else []) + [r["id"], r["periodo"], r["modo"], real_txt, pred, r["acierto"], fuentes]


def informe(detalle, casos, modos, reps, pendientes):
    """Tablas de resultados a partir de los registros (sirve también al regenerar tras reintentar)."""
    cab = (["rep"] if reps > 1 else []) + ["caso", "vs. corte del modelo", "modo", "real", "predicción", "acierto", "fuentes usadas"]
    lineas = ["| " + " | ".join(cab) + " |", "|" + "---|" * len(cab)]
    lineas += ["| " + " | ".join(str(c).replace("|", "/") for c in fila_detalle(r, reps)) + " |" for r in detalle]

    if not pendientes:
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
                if not rs:
                    continue
                ok = sum(r["acierto"].startswith("✓") for r in rs)
                preds = [fmt_decision(r["decision"], r["cambio_pb"]) if "decision" in r else "fallo" for r in rs]
                resumen = ", ".join(f"{x} ×{preds.count(x)}" for x in dict.fromkeys(preds))
                ok_txt = f"{ok}/{len(rs)}" if caso.get("real") else "pendiente"
                lineas.append(f"| {caso['id']} | {modo} | {ok_txt} | {resumen} |")

    lineas += tabla_coste_tiempo(detalle, modos)
    return "\n".join(lineas)


def cabecera(sello, modelo, version, reps, corte, fin_corte, pendientes, fecha_prediccion, nota=""):
    return (
        f"# Evaluación {sello} · modelo {modelo} · agente {ETIQUETA_VERSION[version]}"
        + (f" · {reps} repeticiones" if reps > 1 else "") + "\n\n"
        + f"Corte de conocimiento del modelo: {corte['mes_corte']} (hasta el {fin_corte}). Fuente: {corte['fuente']}\n\n"
        + (f"Predicción hecha el {fecha_prediccion}, antes de las reuniones.\n\n" if pendientes else "")
        + (nota + "\n\n" if nota else "")
    )


def cargar_contexto(proveedor):
    datos = json.loads((RAIZ / "casos.json").read_text(encoding="utf-8"))
    modelo = agente.PROVEEDORES[proveedor]
    corte = datos["cortes_modelo"].get(modelo)
    if corte is None:
        sys.exit(f"casos.json no tiene la fecha de corte de {modelo}: añádela en cortes_modelo.")
    return datos, modelo, corte, ultimo_dia_mes(corte["mes_corte"])


def reintentar_fallos(ruta_json):
    """Repite solo las llamadas fallidas de un archivo de resultados y lo regenera (.json y .md)."""
    ruta = Path(ruta_json)
    if not ruta.is_absolute():
        ruta = RAIZ / ruta
    detalle = json.loads(ruta.read_text(encoding="utf-8"))
    partes = ruta.stem.split("-")          # <fecha>-<hora>-<proveedor>-<versión>[-pendientes]
    pendientes = partes[-1] == "pendientes"
    version = partes[-2] if pendientes else partes[-1]
    proveedor = partes[-3] if pendientes else partes[-2]
    datos, modelo, corte, fin_corte = cargar_contexto(proveedor)
    por_id = {c["id"]: c for c in datos["casos"]}
    fallidos = [i for i, r in enumerate(detalle) if "fallo" in r]
    if not fallidos:
        print("No hay llamadas fallidas en", ruta.name)
        return
    cliente = agente.crear_cliente(proveedor)
    for n, i in enumerate(fallidos, 1):
        viejo = detalle[i]
        print(f"… reintento {n}/{len(fallidos)}: rep {viejo['repeticion']} {viejo['modo']} {viejo['id']}", flush=True)
        nuevo = una_llamada(por_id[viejo["id"]], viejo["modo"], viejo["repeticion"], cliente, proveedor, version, fin_corte)
        nuevo["reintento"] = {"fecha": datetime.now().isoformat(timespec="seconds"), "fallo_anterior": viejo.get("error")}
        detalle[i] = nuevo
    casos = [por_id[i] for i in dict.fromkeys(r["id"] for r in detalle)]
    modos = list(dict.fromkeys(r["modo"] for r in detalle))
    reps = max(r["repeticion"] for r in detalle)
    quedan = sum("fallo" in r for r in detalle)
    nota = (f"Se repitieron {len(fallidos)} llamadas fallidas el {date.today()} "
            f"(quedan {quedan} fallidas). Cada llamada repetida lleva \"reintento\" en el .json.")
    # La fecha de la predicción es la de la última llamada (original o reintento).
    fecha_pred = max(f"{ruta.stem[:4]}-{ruta.stem[4:6]}-{ruta.stem[6:8]}",
                     max((r.get("reintento") or {}).get("fecha", "")[:10] for r in detalle))
    tabla = informe(detalle, casos, modos, reps, pendientes)
    print("\n" + tabla)
    ruta.write_text(json.dumps(detalle, ensure_ascii=False, indent=2), encoding="utf-8")
    ruta.with_suffix(".md").write_text(
        cabecera(ruta.stem, modelo, version, reps, corte, fin_corte, pendientes, fecha_pred, nota) + tabla + "\n",
        encoding="utf-8")
    print(f"\nActualizado {ruta.name} y {ruta.with_suffix('.md').name}: quedan {quedan} fallidas.")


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
    ap.add_argument("--reintentar-fallos", metavar="RESULTADOS.json",
                    help="repite solo las llamadas fallidas de ese archivo y lo regenera")
    args = ap.parse_args()
    if args.reintentar_fallos:
        reintentar_fallos(args.reintentar_fallos)
        return
    modos = args.modos.split(",")
    datos, modelo, corte, fin_corte = cargar_contexto(args.proveedor)
    casos = [c for c in datos["casos"] if (c.get("real") is None) == args.pendientes]
    if args.casos:
        casos = [c for c in casos if c["id"] in args.casos.split(",")]
    if args.periodo != "todos":
        despues = lambda c: date.fromisoformat(c["fecha_reunion"]) > fin_corte
        casos = [c for c in casos if despues(c) == (args.periodo == "despues")]
    if not casos:
        sys.exit("Ningún caso cumple los filtros.")

    cliente = agente.crear_cliente(args.proveedor)
    reps = max(1, args.repeticiones)
    detalle = []
    for rep in range(1, reps + 1):
        for modo in modos:
            for caso in casos:
                etiqueta_rep = f"rep {rep} " if reps > 1 else ""
                print(f"… {etiqueta_rep}{modo:9s} {caso['id']}", flush=True)
                detalle.append(una_llamada(caso, modo, rep, cliente, args.proveedor, args.version, fin_corte))

    tabla = informe(detalle, casos, modos, reps, args.pendientes)
    print("\n" + tabla)
    salida = RAIZ / "resultados"
    salida.mkdir(exist_ok=True)
    sello = (datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{args.proveedor}-{args.version}"
             + ("-pendientes" if args.pendientes else ""))
    (salida / f"{sello}.md").write_text(
        cabecera(sello, modelo, args.version, reps, corte, fin_corte, args.pendientes, date.today()) + tabla + "\n",
        encoding="utf-8")
    (salida / f"{sello}.json").write_text(json.dumps(detalle, ensure_ascii=False, indent=2), encoding="utf-8")
    quedan = sum("fallo" in r for r in detalle)
    print(f"\nGuardado en resultados/{sello}.md y .json")
    if quedan:
        print(f"{quedan} llamadas fallaron. Para repetir solo esas: python evaluar.py --reintentar-fallos resultados/{sello}.json")


if __name__ == "__main__":
    main()

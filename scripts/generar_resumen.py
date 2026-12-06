"""Genera el resumen diario con las selecciones candidatas y lo guarda en salida/.

Uso:  python scripts/generar_resumen.py              (hoy, hora de Bogotá)
      python scripts/generar_resumen.py --manana     (partidos de mañana; lo usa la corrida de la noche)
      python scripts/generar_resumen.py --fecha 2026-12-12
"""
import argparse
import json
import os
from datetime import date, datetime

import pandas as pd

import calibracion as cal
import modelo
from comun import (LIGAS, LONDRES, REGISTRO, SALIDA, BOGOTA, ahora_bogota, historico, hoy_bogota, manana,
                   proximos_partidos)
from mercados import etiqueta, familia, grupo
from seleccion import MAX_CANDIDATOS, elegir_partido, orden

MARGEN_SEGURIDAD = 0.03   # cuota mínima = (1 + 3%) / prob: pide un poco más que la cuota justa
COLS_PRED = ["fecha", "div", "liga", "hora", "local", "visitante", "arbitro", "mercado", "grupo", "familia",
             "prob_modelo", "prob", "prob_mercado", "cuota_ref", "prob_cierre", "resultado"]


def hora_bogota(fecha, hora):
    try:
        hh, mm = str(hora).split(":")[:2]
        dt = datetime(fecha.year, fecha.month, fecha.day, int(hh), int(mm), tzinfo=LONDRES)
        return dt.astimezone(BOGOTA).strftime("%H:%M")
    except Exception:
        return "?"


def arbitros_manuales(dia):
    ruta = REGISTRO / "arbitros_manual.csv"
    if not ruta.exists():
        return {}
    df = pd.read_csv(ruta, dtype=str).fillna("")
    df = df[df["fecha"] == dia.isoformat()]
    return {(r.local.strip().lower(), r.visitante.strip().lower()): r.arbitro.strip() for r in df.itertuples()}


def leer_json(nombre):
    ruta = REGISTRO / nombre
    return json.loads(ruta.read_text()) if ruta.exists() else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fecha", help="AAAA-MM-DD (por defecto hoy en Bogotá)")
    ap.add_argument("--manana", action="store_true", help="partidos de mañana")
    args = ap.parse_args()
    dia = date.fromisoformat(args.fecha) if args.fecha else hoy_bogota()
    if args.manana:
        dia = manana(dia)

    calib, fiab = cal.cargar(), leer_json("fiabilidad.json")
    fx = proximos_partidos()
    if not fx.empty:
        fx = fx[fx["Div"].isin(LIGAS) & (fx["Date"].dt.date == dia)]
    manual = arbitros_manuales(dia)

    predicciones, candidatos, contexto = [], [], []
    for liga, partidos in (fx.groupby("Div") if not fx.empty else []):
        hist = historico(liga, dia)
        mod = modelo.ajustar_liga(hist, dia) if not hist.empty else None
        if mod is None:
            print(f"[aviso] sin histórico suficiente para {liga}")
            continue
        for _, fila in partidos.sort_values("Time").iterrows():
            loc, vis = fila["HomeTeam"], fila["AwayTeam"]
            ref = fila.get("Referee")
            arb = manual.get((loc.lower(), vis.lower())) or (ref.strip() if isinstance(ref, str) else "")
            probs, info, mk = modelo.predecir(mod, loc, vis, arb, fila)
            hora = hora_bogota(dia, fila.get("Time"))
            contexto.append(linea_contexto(loc, vis, liga, hora, info))
            filas = []
            for clave, p in probs.items():
                g = grupo(clave)
                p_mkt, cuota_mkt = mk.get(clave, (None, None))
                filas.append(dict(fecha=dia.isoformat(), div=liga, liga=LIGAS[liga], hora=hora, local=loc,
                                  visitante=vis, arbitro=arb, mercado=clave, grupo=g, familia=familia(clave),
                                  prob_modelo=round(p, 4), prob=round(cal.aplicar(p, g, calib), 4),
                                  prob_mercado=round(p_mkt, 4) if p_mkt else None, cuota_ref=cuota_mkt,
                                  prob_cierre=None, resultado=None))
            predicciones += filas
            candidatos += [dict(c) for c in elegir_partido([dict(f) for f in filas], fiab)]

    candidatos = sorted(candidatos, key=orden)[:MAX_CANDIDATOS]
    for c in candidatos:
        c["cuota_justa"] = round(1 / c["prob"], 2)
        c["cuota_min"] = round((1 + MARGEN_SEGURIDAD) / c["prob"], 2)
    asignar_ids(dia, candidatos)
    guardar_predicciones(predicciones)
    guardar_candidatos(candidatos)
    escribir_resumen(dia, candidatos, contexto, fiab)


def linea_contexto(loc, vis, liga, hora, info):
    s = f"- {loc} vs {vis} ({LIGAS[liga]}, {hora} Bogotá) | goles esperados {info['lam_h']:.2f}-{info['lam_a']:.2f}"
    if info["ancla_mercado"]:
        s += " (mezclado con cuotas)"
    if "mu_corners" in info:
        s += f" | córners esperados {info['mu_corners']:.1f}"
    if "mu_tarjetas" in info:
        s += f" | tarjetas esperadas {info['mu_tarjetas']:.1f}"
    if info["arbitro"]:
        tend = "" if not info["n_arb"] else (
            f", saca {abs(info['factor_arb'] - 1):.0%} {'más' if info['factor_arb'] > 1 else 'menos'} tarjetas "
            f"de lo esperado en {info['n_arb']} partidos; no se usa en el cálculo")
        s += f" | árbitro {info['arbitro']}{tend}"
    if info["equipo_nuevo"]:
        s += f" | SIN HISTORIAL: {', '.join(info['equipo_nuevo'])} (recién ascendido o nombre distinto; ojo)"
    return s


def asignar_ids(dia, cands):
    """Si el script corre dos veces el mismo día, conserva los id ya publicados (C1, C2...)."""
    previos, ultimo = {}, 0
    ruta = REGISTRO / "candidatos.csv"
    if ruta.exists():
        df = pd.read_csv(ruta, dtype=str)
        df = df[df["fecha"] == dia.isoformat()]
        previos = {(r.local, r.visitante, r.mercado): r.id for r in df.itertuples()}
        ultimo = max([int(i[1:]) for i in previos.values()] or [0])
    for c in cands:
        c["id"] = previos.get((c["local"], c["visitante"], c["mercado"]))
        if not c["id"]:
            ultimo += 1
            c["id"] = f"C{ultimo}"
    cands.sort(key=lambda c: int(c["id"][1:]))


def _fusionar(ruta, nuevo: pd.DataFrame, clave):
    """Agrega filas nuevas sin pisar nunca una fila que ya tiene resultado."""
    if ruta.exists():
        viejo = pd.read_csv(ruta, dtype={"resultado": "Int64"})
        resueltos = viejo[viejo["resultado"].notna()].set_index(clave).index
        nuevo = nuevo[~nuevo.set_index(clave).index.isin(resueltos)]
        viejo = viejo[~viejo.set_index(clave).index.isin(nuevo.set_index(clave).index)]
        nuevo = pd.concat([viejo, nuevo], ignore_index=True)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    nuevo.to_csv(ruta, index=False)


def guardar_predicciones(filas):
    """Todas las probabilidades de todos los partidos, un archivo por mes (registro/predicciones/AAAA-MM.csv)."""
    if not filas:
        return
    df = pd.DataFrame(filas)[COLS_PRED]
    for mes, d in df.groupby(df["fecha"].str[:7]):
        _fusionar(REGISTRO / "predicciones" / f"{mes}.csv", d, ["fecha", "local", "visitante", "mercado"])


def guardar_candidatos(cands):
    if not cands:
        return
    cols = ["fecha", "id", "liga", "div", "hora", "local", "visitante", "arbitro", "mercado", "familia", "grupo",
            "prob_modelo", "prob", "cuota_justa", "cuota_min", "cuota_ref", "prob_mercado", "edge", "resultado"]
    df = pd.DataFrame(cands).reindex(columns=cols)
    _fusionar(REGISTRO / "candidatos.csv", df, ["fecha", "local", "visitante", "mercado"])


def _fmt_edge(e):
    return "-" if e is None or e != e else f"{e:+.1%}"


def _fiab(fiab, g):
    f = fiab.get(g)
    if not f:
        return "-"
    s = f["skill"]
    return "alta" if s >= 0.08 else "media" if s >= 0.02 else "baja"


def escribir_resumen(dia, cands, contexto, fiab):
    SALIDA.mkdir(exist_ok=True)
    repo = os.environ.get("GITHUB_REPOSITORY", "TU_USUARIO/apuestas-ia")
    L = [f"RESUMEN DEL DÍA {dia.isoformat()} (generado {ahora_bogota():%Y-%m-%d %H:%M} Bogotá)", ""]
    if not cands:
        L.append("No hay partidos de las ligas seguidas en esta fecha, o ninguno tiene selecciones en el rango. "
                 "Hoy no hay combinada.")
    else:
        L += ["CANDIDATOS",
              "prob = probabilidad del modelo ya calibrada | cuota_justa = 1/prob | cuota_min = cuota mínima de tu "
              "casa para que valga la pena (justa + 3%) | cuota_ref = promedio de casas (solo 1X2 y 2.5 goles) | "
              "edge = prob − prob del mercado sin margen | fiab = qué tan bien predice el modelo ese tipo de "
              "mercado en el backtest", "",
              "id | hora | liga | partido | mercado | prob | cuota_justa | cuota_min | cuota_ref | edge | fiab"]
        for c in cands:
            ref = c.get("cuota_ref")
            L.append(f"{c['id']} | {c['hora']} | {c['liga']} | {c['local']} vs {c['visitante']} | "
                     f"{etiqueta(c['mercado'])} | {c['prob']:.0%} | {c['cuota_justa']:.2f} | {c['cuota_min']:.2f} | "
                     f"{ref if ref else '-'} | {_fmt_edge(c.get('edge'))} | {_fiab(fiab, c['grupo'])}")
        L += ["", "CONTEXTO DEL MODELO POR PARTIDO"] + contexto
        L += ["", "REGISTRAR LA COMBINADA (un clic): abre este enlace cambiando ids y cuotas, y pulsa 'Create'",
              f"https://github.com/{repo}/issues/new?title=picks&body={dia.isoformat()},C1@1.30,C4@1.45"]
    rend = REGISTRO / "rendimiento.txt"
    L += ["", rend.read_text() if rend.exists() else "RENDIMIENTO: aún no hay selecciones evaluadas."]
    bt = REGISTRO / "backtest.txt"
    if bt.exists():
        clave = lambda l: (l.startswith(("BACKTEST", "   dijo")) or ("n=" in l and "pasó" in l)
                           or "Combinadas de 5" in l or "Brier cierre" in l)
        L += ["", "BACKTEST (resumen; informe completo en registro/backtest.txt)"]
        L += [l for l in bt.read_text().splitlines() if clave(l)][:24]
    texto = "\n".join(L) + "\n"
    (SALIDA / f"resumen_{dia.isoformat()}.txt").write_text(texto)
    (SALIDA / "ultimo_resumen.txt").write_text(texto)
    print(texto)


if __name__ == "__main__":
    main()

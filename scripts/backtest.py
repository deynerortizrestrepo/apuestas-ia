"""Backtest "walk-forward": prueba el modelo sobre partidos ya jugados como si fuera el día del partido.

Para cada fecha, el modelo solo ve los partidos anteriores a esa fecha. Así sabes en minutos, y no
en 3 meses, si las probabilidades del modelo se cumplen.

Uso:  python scripts/backtest.py                    (temporada pasada completa + la actual hasta hoy)
      python scripts/backtest.py --temporadas 2425,2526

Escribe:
  registro/backtest.txt                   -> informe para leer (y para Claude)
  registro/backtest_predicciones.csv.gz   -> todas las predicciones (base de la calibración)
  registro/fiabilidad.json                -> qué tan bien predice el modelo cada tipo de mercado
  registro/calibracion.json               -> corrección inicial (evaluar.py la va actualizando)
"""
import argparse
import json
import time

import numpy as np
import pandas as pd

import calibracion as cal
import modelo
from comun import LIGAS, REGISTRO, codigo_temporada, hoy_bogota, temporada
from mercados import cuotas_mercado, familia, grupo, resultado
from seleccion import P_OBJETIVO, elegir_partido

RUTA_PRED = REGISTRO / "backtest_predicciones.csv.gz"
RUTA_FIAB = REGISTRO / "fiabilidad.json"


def predicciones_liga(liga: str, cods_objetivo: list[str]) -> pd.DataFrame:
    cods = sorted(set(cods_objetivo) | {_anterior(c) for c in cods_objetivo})
    partes = []
    for c in cods:
        df = temporada(liga, c, max_edad_horas=6 if c == codigo_temporada(hoy_bogota()) else 24 * 30)
        if not df.empty:
            partes.append(df.assign(cod=c))
    if not partes:
        print(f"[aviso] {liga}: sin datos")
        return pd.DataFrame()
    todo = pd.concat(partes, ignore_index=True).sort_values("Date").reset_index(drop=True)
    filas = []
    for d in sorted(todo.loc[todo["cod"].isin(cods_objetivo), "Date"].dt.date.unique()):
        validas = {codigo_temporada(d), codigo_temporada(d, 1)}
        hist = todo[(todo["Date"].dt.date < d) & todo["cod"].isin(validas)]
        mod = modelo.ajustar_liga(hist, d)
        if mod is None:
            continue
        for _, fila in todo[todo["Date"].dt.date == d].iterrows():
            ref = fila.get("Referee")
            arb = ref.strip() if isinstance(ref, str) else ""
            probs, info, mk = modelo.predecir(mod, fila["HomeTeam"], fila["AwayTeam"], arb, fila)
            cierre = cuotas_mercado(fila, cierre=True)
            for clave, p in probs.items():
                r = resultado(clave, fila)
                if r is None:
                    continue
                filas.append(dict(fecha=d.isoformat(), div=liga, local=fila["HomeTeam"], visitante=fila["AwayTeam"],
                                  mercado=clave, grupo=grupo(clave), familia=familia(clave),
                                  prob_modelo=round(p, 4), prob_mercado=_p(mk, clave), prob_cierre=_p(cierre, clave),
                                  resultado=r))
    return pd.DataFrame(filas)


def _p(mk, clave):
    v = mk.get(clave)
    return round(v[0], 4) if v else np.nan


def _anterior(cod):
    a = int(cod[:2])
    return f"{(a - 1) % 100:02d}{a % 100:02d}"


def _pct(x):
    return f"{x:.0%}"


def informe(pred: pd.DataFrame, calib_oos: dict, corte: str) -> list[str]:
    L = []
    # tasa base por mercado (incluye línea): la referencia "tonta" que hay que superar
    base = pred.groupby("mercado")["resultado"].transform("mean")
    L.append("1) CALIDAD POR TIPO DE MERCADO (todo el backtest, probabilidades sin calibrar)")
    L.append("   skill > 0 = el modelo predice mejor que la tasa histórica de ese mercado; "
             "más alto es mejor (0.05 ya es útil en apuestas)")
    L.append(f"   {'grupo':<18}{'n':>7}{'acierto':>9}{'prob media':>12}{'Brier':>8}{'skill':>8}")
    fiab = {}
    for g, d in pred.groupby("grupo"):
        m = cal.metricas(d["resultado"], d["prob_modelo"], base.loc[d.index])
        fiab[g] = {"n": m["n"], "skill": round(m["skill"], 4), "brier": round(m["brier"], 4)}
        L.append(f"   {g:<18}{m['n']:>7}{_pct(m['aciertos']):>9}{_pct(m['prob_media']):>12}"
                 f"{m['brier']:>8.3f}{m['skill']:>8.3f}")

    # calibración fuera de muestra: se ajusta con la primera mitad y se mide en la segunda
    prueba = pred[pred["fecha"] >= corte].copy()
    prueba["prob"] = [cal.aplicar(p, g, calib_oos) for p, g in zip(prueba["prob_modelo"], prueba["grupo"])]
    L += ["", f"2) ¿AYUDA LA CALIBRACIÓN? (ajustada con partidos antes de {corte}, medida después)"]
    for f, d in prueba.groupby("familia"):
        a = cal.metricas(d["resultado"], d["prob_modelo"])["brier"]
        b = cal.metricas(d["resultado"], d["prob"])["brier"]
        L.append(f"   {f:<10} Brier sin calibrar {a:.4f} -> calibrado {b:.4f} ({'mejora' if b < a else 'no mejora'})")

    L += ["", "3) CALIBRACIÓN EN LA ZONA QUE SE APUESTA (segunda mitad, prob. calibrada)",
          "   Si el modelo dice 70-80%, debería pasar entre 70% y 80% de las veces."]
    for t, n, pm, y in cal.tabla_calibracion(prueba["resultado"], prueba["prob"], (0.5, 0.6, 0.7, 0.8, 0.9, 1.0)):
        L.append(f"   dijo {t:<9} pasó {y:.0%}  (prob media {pm:.0%}, n={n})")

    # candidatas simuladas igual que en el resumen diario
    cands = []
    for _, d in prueba.groupby(["fecha", "local", "visitante"]):
        cands += elegir_partido(d.to_dict("records"))
    c = pd.DataFrame(cands)
    if len(c):
        L += ["", "4) CANDIDATAS SIMULADAS (las que el resumen diario te habría mostrado)"]
        for f, d in c.groupby("familia"):
            L.append(f"   {f:<10} n={len(d):>5} | prob media {d['prob'].mean():.0%} | pasó {d['resultado'].mean():.0%}")
        # combinadas de 5 patas de partidos distintos, las 5 más cercanas al objetivo de cada día
        combos = []
        for _, d in c.groupby("fecha"):
            d = d.assign(dist=(d["prob"] - P_OBJETIVO).abs()).sort_values("dist")
            d = d.drop_duplicates(["local", "visitante"]).head(5)
            if len(d) == 5:
                combos.append((float(np.prod(d["prob"])), int(d["resultado"].all())))
        if combos:
            pc, gano = np.mean([x[0] for x in combos]), np.mean([x[1] for x in combos])
            L.append(f"   Combinadas de 5 patas: {len(combos)} días | el modelo esperaba ganar {pc:.0%} "
                     f"| se ganaron {gano:.0%}")
            L.append(f"   (para ganar dinero, la cuota total debe ser mayor que {1 / max(pc, 1e-9):.1f} en promedio)")

    mk = prueba.dropna(subset=["prob_cierre"])
    if len(mk):
        L += ["", "5) MODELO CONTRA EL MERCADO (cuotas de cierre sin margen; el cierre de Pinnacle es "
              "el estándar más difícil)", "   Si el Brier del modelo es mayor que el del cierre, el mercado sabe más."]
        for g, d in mk.groupby("grupo"):
            a = cal.metricas(d["resultado"], d["prob"])["brier"]
            b = cal.metricas(d["resultado"], d["prob_cierre"])["brier"]
            L.append(f"   {g:<18} n={len(d):>5} | Brier modelo {a:.4f} | Brier cierre {b:.4f} | "
                     f"{'GANA EL MODELO' if a < b else 'gana el mercado'}")
    return L, fiab


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--temporadas", help="códigos separados por coma, p. ej. 2526,2627")
    ap.add_argument("--ligas", help="códigos separados por coma (por defecto las de comun.py)")
    args = ap.parse_args()
    hoy = hoy_bogota()
    cods = args.temporadas.split(",") if args.temporadas else [codigo_temporada(hoy, 1), codigo_temporada(hoy)]
    ligas = args.ligas.split(",") if args.ligas else list(LIGAS)

    t0 = time.time()
    partes = []
    for liga in ligas:
        df = predicciones_liga(liga, cods)
        print(f"{liga}: {df['fecha'].nunique() if len(df) else 0} fechas, {len(df)} predicciones")
        if len(df):
            partes.append(df)
    if not partes:
        print("Sin datos para el backtest.")
        return
    pred = pd.concat(partes, ignore_index=True).sort_values("fecha").reset_index(drop=True)

    fechas = np.sort(pred["fecha"].unique())
    corte = fechas[len(fechas) // 2]
    calib_oos = cal.ajustar_todo(pred[pred["fecha"] < corte])
    L = [f"BACKTEST DEL MODELO ({', '.join(LIGAS.get(l, l) for l in ligas)}; temporadas {', '.join(cods)})",
         f"{pred[['fecha', 'local', 'visitante']].drop_duplicates().shape[0]} partidos, "
         f"{len(pred)} predicciones, del {fechas[0]} al {fechas[-1]}",
         f"Parámetros: vida media {modelo.VIDA_MEDIA_DIAS} d, K_EQUIPO {modelo.K_EQUIPO}, "
         f"PESO_TIROS {modelo.PESO_TIROS}, DIXON_COLES {modelo.DIXON_COLES}, W_MERCADO {modelo.W_MERCADO}", ""]
    cuerpo, fiab = informe(pred, calib_oos, corte)
    L += cuerpo

    calib = cal.ajustar_todo(pred)
    cal.guardar(calib)
    RUTA_FIAB.write_text(json.dumps(fiab, indent=2, sort_keys=True))
    pred.to_csv(RUTA_PRED, index=False, compression="gzip")
    L += ["", f"Calibración guardada para {len(calib)} grupos de mercado. Tiempo: {time.time() - t0:.0f} s"]
    texto = "\n".join(L) + "\n"
    (REGISTRO / "backtest.txt").write_text(texto)
    print(texto)


if __name__ == "__main__":
    main()

"""Resuelve las predicciones pasadas con los resultados reales, mide el rendimiento y recalibra el modelo.

Escribe:
  registro/predicciones/*.csv -> columnas 'resultado' y 'prob_cierre' (cuota de cierre sin margen)
  registro/candidatos.csv     -> columna 'resultado'
  registro/rendimiento.txt    -> resumen que va en el resumen del día siguiente
  registro/calibracion.json   -> corrección por grupo de mercado (backtest + resultados reales)
"""
import json

import numpy as np
import pandas as pd

import calibracion as cal
from comun import REGISTRO, hoy_bogota, historico
from mercados import cuotas_mercado, etiqueta, familia, resultado

HOY = hoy_bogota()
PESO_REAL = 3.0   # en la calibración, cada resultado real vale como 3 del backtest


def _partidos(div, cache):
    if div not in cache:
        cache[div] = historico(div, HOY, temporadas=2)
    return cache[div]


def resolver(df: pd.DataFrame, cache: dict) -> tuple[pd.DataFrame, int]:
    """Llena 'resultado' (y 'prob_cierre' si existe la columna) de las filas pendientes ya jugadas."""
    pend = df["resultado"].isna() & (pd.to_datetime(df["fecha"]).dt.date < HOY)
    nuevos = 0
    if not pend.any():
        return df, 0
    for (fecha, div, loc, vis), idx in df[pend].groupby(["fecha", "div", "local", "visitante"]).groups.items():
        h = _partidos(div, cache)
        if h.empty:
            continue
        m = h[(h["Date"].dt.date == pd.Timestamp(fecha).date()) & (h["HomeTeam"] == loc) & (h["AwayTeam"] == vis)]
        if m.empty:
            continue
        fila = m.iloc[0]
        cierre = cuotas_mercado(fila, cierre=True) if "prob_cierre" in df.columns else {}
        for i in idx:
            r = resultado(df.at[i, "mercado"], fila)
            if r is not None:
                df.at[i, "resultado"] = r
                nuevos += 1
            if df.at[i, "mercado"] in cierre:
                df.at[i, "prob_cierre"] = round(cierre[df.at[i, "mercado"]][0], 4)
    return df, nuevos


def cargar_predicciones(cache) -> pd.DataFrame:
    carpeta = REGISTRO / "predicciones"
    partes = []
    for ruta in sorted(carpeta.glob("*.csv")) if carpeta.exists() else []:
        df = pd.read_csv(ruta, dtype={"resultado": "Int64"})
        if df["resultado"].isna().any():
            df["prob_cierre"] = pd.to_numeric(df["prob_cierre"], errors="coerce").astype(object)
            df, n = resolver(df, cache)
            if n:
                df.to_csv(ruta, index=False)
                print(f"{ruta.name}: {n} predicciones resueltas")
        partes.append(df)
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()


def recalibrar(pred_real: pd.DataFrame):
    """Calibración = backtest + resultados reales (estos pesan más)."""
    partes = []
    ruta_bt = REGISTRO / "backtest_predicciones.csv.gz"
    if ruta_bt.exists():
        bt = pd.read_csv(ruta_bt, usecols=["grupo", "prob_modelo", "resultado"])
        partes.append(bt.assign(peso=1.0))
    if len(pred_real):
        partes.append(pred_real[["grupo", "prob_modelo", "resultado"]].assign(peso=PESO_REAL))
    if not partes:
        return {}
    df = pd.concat(partes, ignore_index=True)
    df["resultado"] = df["resultado"].astype(float)
    calib = cal.ajustar_todo(df, "peso")
    if calib:
        cal.guardar(calib)
    return calib


def tasas_base() -> dict:
    """Tasa histórica de acierto de cada mercado (sale del backtest)."""
    ruta = REGISTRO / "backtest_predicciones.csv.gz"
    if not ruta.exists():
        return {}
    bt = pd.read_csv(ruta, usecols=["mercado", "resultado"])
    return bt.groupby("mercado")["resultado"].mean().to_dict()


def leer_fiabilidad() -> dict:
    ruta = REGISTRO / "fiabilidad.json"
    return json.loads(ruta.read_text()) if ruta.exists() else {}


def familia_de_grupo(g: str) -> str:
    return familia(g if g.count("_") != 1 or g.startswith(("1x2", "dc", "ambos")) else g + "_0.5")


def bloque(df, titulo, base=None):
    if df.empty:
        return []
    m = cal.metricas(df["resultado"].astype(float), df["prob"].astype(float), base)
    return [f"{titulo}: n={m['n']} | aciertos {m['aciertos']:.0%} | prob. media dicha {m['prob_media']:.0%} | "
            f"Brier {m['brier']:.3f} (ref. {m['brier_ref']:.3f}; menor es mejor)"]


def main():
    cache = {}
    pred = cargar_predicciones(cache)
    real = pred[pred["resultado"].notna()].copy() if len(pred) else pd.DataFrame()
    L = ["RENDIMIENTO DEL MODELO EN PARTIDOS REALES (todas las predicciones de todos los partidos)",
         "  skill = mejora sobre la tasa histórica de cada mercado (>0 bien; compara con el backtest)"]
    tasas, fiab = tasas_base(), leer_fiabilidad()
    if real.empty:
        L.append("  Aún no hay predicciones resueltas (football-data publica resultados con 1-3 días de retraso).")
    else:
        real["resultado"] = real["resultado"].astype(float)
        base = real["mercado"].map(tasas).fillna(real.groupby("mercado")["resultado"].transform("mean"))
        for fam, g in real.groupby("familia"):
            m = cal.metricas(g["resultado"], g["prob"], base.loc[g.index])
            bt = [v["skill"] for k, v in fiab.items() if familia_de_grupo(k) == fam]
            L.append(f"  {fam:<10} partidos={g[['fecha', 'local']].drop_duplicates().shape[0]:>4} | "
                     f"Brier {m['brier']:.3f} | skill real {m['skill']:+.3f}"
                     + (f" | skill backtest {np.mean(bt):+.3f}" if bt else ""))
        mk = real.dropna(subset=["prob_cierre"])
        mk = mk[mk["mercado"].isin(["1x2_local", "1x2_empate", "1x2_visitante", "goles_mas_2.5", "goles_menos_2.5"])]
        if len(mk) >= 30:
            a = cal.metricas(mk["resultado"], mk["prob"])["brier"]
            b = cal.metricas(mk["resultado"], mk["prob_cierre"].astype(float))["brier"]
            L.append(f"  Modelo vs cuota de cierre (1X2 y 2.5 goles, n={len(mk)}): Brier modelo {a:.4f} vs "
                     f"mercado {b:.4f} -> {'el modelo gana' if a < b else 'el mercado sabe más (normal)'}")

    calib = recalibrar(real)
    if calib:
        cambios = []
        for g, c in sorted(calib.items()):
            q = cal.aplicar(0.75, g, calib)
            if abs(q - 0.75) >= 0.01:
                cambios.append(f"{g} 75%→{q:.0%}")
        if cambios:
            L.append("  Corrección de calibración (cómo queda un 75% del modelo): " + ", ".join(cambios))

    L += [""] + rendimiento_candidatos(cache)
    L += [""] + rendimiento_picks()
    texto = "\n".join(L) + "\n"
    (REGISTRO / "rendimiento.txt").write_text(texto)
    print(texto)


def rendimiento_candidatos(cache):
    ruta = REGISTRO / "candidatos.csv"
    if not ruta.exists():
        return ["CANDIDATAS: aún no hay registro."]
    cands = pd.read_csv(ruta, dtype={"resultado": "Int64"})
    cands, n = resolver(cands, cache)
    if n:
        cands.to_csv(ruta, index=False)
    res = cands[cands["resultado"].notna()].copy()
    L = ["CANDIDATAS (las que el resumen te mostró, las hayas elegido o no)"]
    if res.empty:
        return L + ["  Aún sin resultados."]
    res["resultado"] = res["resultado"].astype(float)
    L += bloque(res, "  Total")
    for fam, g in res.groupby("familia"):
        L += bloque(g, f"  {fam}")
    L.append("  Calibración (de lo que el modelo dijo X%, cuánto pasó):")
    for t, n, pm, y in cal.tabla_calibracion(res["resultado"], res["prob"], (0.6, 0.7, 0.8, 0.9, 1.0)):
        L.append(f"    dijo {t}: pasó {y:.0%} (n={n})")
    rec = res[(pd.to_datetime(res["fecha"]).dt.date >= HOY - pd.Timedelta(days=14))
              & (res["resultado"] == 0) & (res["prob"] >= 0.75)].tail(10)
    if len(rec):
        L.append("  Fallos recientes con prob >= 75% (revisar si el contexto lo anticipaba):")
        for _, r in rec.iterrows():
            arb = r["arbitro"] if isinstance(r["arbitro"], str) else "-"
            L.append(f"    {r['fecha']} {r['local']} vs {r['visitante']}: {etiqueta(r['mercado'])} "
                     f"({r['prob']:.0%}) árbitro={arb}")
    return L


def rendimiento_picks():
    ruta = REGISTRO / "picks.csv"
    picks = pd.read_csv(ruta, dtype={"fecha": str, "id": str}) if ruta.exists() else pd.DataFrame()
    if picks.empty:
        return ["MIS COMBINADAS: sin registros en picks.csv"]
    if not (REGISTRO / "candidatos.csv").exists():
        return ["MIS COMBINADAS: hay picks pero aún no hay candidatos.csv"]
    cands = pd.read_csv(REGISTRO / "candidatos.csv", dtype={"resultado": "Int64"})
    archivos = sorted((REGISTRO / "predicciones").glob("*.csv"))
    pred = (pd.concat([pd.read_csv(r) for r in archivos], ignore_index=True) if archivos else
            pd.DataFrame(columns=["fecha", "local", "visitante", "mercado", "prob_cierre"]))
    df = picks.merge(cands[["fecha", "id", "local", "visitante", "mercado", "familia", "prob", "resultado"]],
                     on=["fecha", "id"], how="left")
    df = df.merge(pred[["fecha", "local", "visitante", "mercado", "prob_cierre"]],
                  on=["fecha", "local", "visitante", "mercado"], how="left")
    for c in ("cuota_tomada", "cuota_cierre", "prob_cierre"):
        df[c] = pd.to_numeric(df.get(c), errors="coerce")
    L = ["MIS COMBINADAS (paper trading, 1 unidad por combinada)"]
    sin = df["mercado"].isna().sum()
    if sin:
        L.append(f"  Aviso: {sin} filas de picks.csv no coinciden con ningún candidato (revisa fecha/id).")
    res = df[df["resultado"].notna()]
    if len(res):
        y = res["resultado"].astype(float)
        L.append(f"  Patas elegidas: n={len(res)} | aciertos {y.mean():.0%} | prob. media {res['prob'].mean():.0%}")
        ev = (res["prob"] * res["cuota_tomada"] - 1).mean()
        L.append(f"  Valor esperado medio por pata según el modelo: {ev:+.1%}")
    # CLV automático: cuota que tomaste contra la probabilidad de cierre sin margen (1X2, doble op., 2.5 goles)
    auto = df.dropna(subset=["cuota_tomada", "prob_cierre"])
    if len(auto):
        v = auto["cuota_tomada"] * auto["prob_cierre"] - 1
        L.append(f"  CLV automático (vs cierre sin margen) en {len(auto)} patas: {v.mean():+.1%} "
                 f"({(v > 0).mean():.0%} positivas). Positivo sostenido = le ganas al mercado.")
    man = df.dropna(subset=["cuota_tomada", "cuota_cierre"])
    if len(man):
        v = man["cuota_tomada"] / man["cuota_cierre"] - 1
        L.append(f"  CLV manual (tu cuota vs cuota final de tu casa) en {len(man)} patas: {v.mean():+.1%} "
                 f"({(v > 0).mean():.0%} positivas)")
    comb = []
    for f, g in df.groupby("fecha"):
        if g["resultado"].isna().any():
            continue
        cuota = float(np.prod(g["cuota_tomada"]))
        comb.append((f, len(g), cuota, bool((g["resultado"] == 1).all()), float(np.prod(g["prob"]))))
    if comb:
        ganancia = sum((c - 1) if gano else -1 for _, _, c, gano, _ in comb)
        esperado = sum(p * c - 1 for _, _, c, _, p in comb)
        L.append(f"  Combinadas resueltas: {len(comb)} | ganadas {sum(c[3] for c in comb)} | "
                 f"resultado {ganancia:+.2f} u. (ROI {ganancia / len(comb):+.0%}) | el modelo esperaba {esperado:+.2f} u.")
        for f, n, c, gano, p in comb[-5:]:
            L.append(f"    {f}: {n} patas, cuota {c:.2f}, prob. modelo {p:.0%}, {'GANADA' if gano else 'perdida'}")
    return L


if __name__ == "__main__":
    main()

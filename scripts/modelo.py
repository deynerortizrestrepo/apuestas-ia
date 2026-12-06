"""Modelo estadístico: fuerzas de ataque/defensa por equipo para goles, córners y tarjetas.

Lo usan tanto el resumen diario como el backtest, así que lo que mide el backtest es exactamente
lo que corre cada día.
"""
from datetime import date

import numpy as np
import pandas as pd

from mercados import cuotas_mercado, lambdas_mercado, probabilidades

# --- Parámetros del modelo (puedes ajustarlos; después vuelve a correr el backtest) ---
# Vida media: un partido de hace N días pesa la mitad que uno de ayer.
# K: "partidos ficticios" de promedio de liga que suavizan a cada equipo (más alto = más prudente).
# Valores elegidos con el backtest de 2025-26 en las 5 grandes ligas y comprobados en 2024-25.
VIDA_MEDIA_DIAS = {"goles": 365, "tiros": 365, "xg": 365, "corners": 400, "tarjetas": 250}
K_EQUIPO = {"goles": 6, "tiros": 6, "xg": 6, "corners": 60, "tarjetas": 12}
K_ARBITRO = 8           # ídem para el árbitro
USAR_ARBITRO = False    # el backtest (Premier 2024-25 y 2025-26) mostró que ajustar tarjetas por árbitro
                        # EMPEORABA las predicciones. Se sigue mostrando el dato para que Claude lo considere.
PESO_TIROS = 0.6        # goles esperados: mezcla de goles reales y tiros a puerta (menos ruido que los goles)
PESO_XG = 0.5           # si football-data trae xG (HxG/AxG) se mezcla con este peso
DIXON_COLES = True      # corrige la frecuencia de 0-0, 1-0, 0-1 y 1-1 (mejora empates y "ambos marcan")
W_MERCADO = 0.5         # 0 = solo modelo; 1 = goles esperados sacados 100% de las cuotas (1X2 y 2.5)

UNO = {"att_c": 1.0, "def_c": 1.0, "att_f": 1.0, "def_f": 1.0}


def pesos(fechas: pd.Series, hoy: date, vida: float) -> np.ndarray:
    dias = (pd.Timestamp(hoy) - fechas).dt.days.clip(lower=0).to_numpy()
    return 0.5 ** (dias / vida)


def _col(df, c):
    return pd.to_numeric(df[c], errors="coerce").to_numpy(float) if c in df.columns else np.full(len(df), np.nan)


def preparar(hist: pd.DataFrame) -> pd.DataFrame:
    hist = hist.copy()
    for c in ("FTHG", "FTAG", "HY", "AY", "HR", "AR", "HC", "AC", "HST", "AST", "HxG", "AxG"):
        hist[c] = _col(hist, c)
    hist["tar_h"] = hist["HY"] + np.nan_to_num(hist["HR"])
    hist["tar_a"] = hist["AY"] + np.nan_to_num(hist["AR"])
    return hist


def fuerzas(df, hoy, tipo, col_h, col_a, minimo=30):
    """Fuerzas multiplicativas de ataque/defensa en casa y fuera, suavizadas hacia 1 (promedio de liga)."""
    w, K = pesos(df["Date"], hoy, VIDA_MEDIA_DIAS[tipo]), K_EQUIPO[tipo]
    xh, xa = df[col_h].to_numpy(float), df[col_a].to_numpy(float)
    ok = ~np.isnan(xh) & ~np.isnan(xa)
    if ok.sum() < minimo:
        return None
    local, visita = df["HomeTeam"].to_numpy()[ok], df["AwayTeam"].to_numpy()[ok]
    w, xh, xa = w[ok], xh[ok], xa[ok]
    H, A = np.average(xh, weights=w), np.average(xa, weights=w)
    f = {}
    for t in set(local) | set(visita):
        c, fu = local == t, visita == t
        sw_c, sw_f = w[c].sum(), w[fu].sum()
        f[t] = {
            "att_c": ((w[c] * xh[c]).sum() + K * H) / (sw_c + K) / H,
            "def_c": ((w[c] * xa[c]).sum() + K * A) / (sw_c + K) / A,
            "att_f": ((w[fu] * xa[fu]).sum() + K * A) / (sw_f + K) / A,
            "def_f": ((w[fu] * xh[fu]).sum() + K * H) / (sw_f + K) / H,
        }
    mod = {"H": H, "A": A, "f": f}
    # Sobredispersión del total (binomial negativa) medida sobre lo que el modelo NO explica.
    eh, ea = esperado_vec(mod, local, visita)
    mu, tot = eh + ea, xh + xa
    exceso = np.sum(w * ((tot - mu) ** 2 - mu))
    mod["r"] = float(np.sum(w * mu ** 2) / exceso) if exceso > 0 else None
    if mod["r"] is not None and mod["r"] > 200:
        mod["r"] = None  # prácticamente Poisson
    return mod


def esperado(mod, local, visita):
    fl, fv = mod["f"].get(local, UNO), mod["f"].get(visita, UNO)
    return mod["H"] * fl["att_c"] * fv["def_f"], mod["A"] * fv["att_f"] * fl["def_c"]


def esperado_vec(mod, locales, visitas):
    f = mod["f"]
    g = lambda equipos, k: np.array([f.get(t, UNO)[k] for t in equipos])
    return (mod["H"] * g(locales, "att_c") * g(visitas, "def_f"),
            mod["A"] * g(visitas, "att_f") * g(locales, "def_c"))


def _rho_dixon_coles(hist, w, lh, la):
    x, y = hist["FTHG"].to_numpy(), hist["FTAG"].to_numpy()
    mejor, mejor_ll = 0.0, -np.inf
    for rho in np.arange(-0.20, 0.101, 0.01):
        tau = np.ones_like(lh)
        tau = np.where((x == 0) & (y == 0), 1 - lh * la * rho, tau)
        tau = np.where((x == 0) & (y == 1), 1 + lh * rho, tau)
        tau = np.where((x == 1) & (y == 0), 1 + la * rho, tau)
        tau = np.where((x == 1) & (y == 1), 1 - rho, tau)
        if (tau <= 0).any():
            continue
        ll = np.sum(w * np.log(tau))
        if ll > mejor_ll:
            mejor, mejor_ll = float(rho), ll
    return round(mejor, 3)


def _arbitros(hist, mt):
    """Efecto del árbitro medido sobre lo que el modelo de equipos NO explica.

    Se compara lo que sacó cada árbitro con lo que el modelo esperaba en SUS partidos. Así no se
    cuenta dos veces que a los árbitros estrictos les tocan los partidos calientes.
    """
    if mt is None or "Referee" not in hist.columns:
        return None
    h = hist.dropna(subset=["tar_h", "tar_a"])
    h = h[h["Referee"].astype(str).str.strip().replace({"nan": ""}) != ""]
    if h.empty:
        return None
    eh, ea = esperado_vec(mt, h["HomeTeam"].to_numpy(), h["AwayTeam"].to_numpy())
    df = pd.DataFrame({"arb": h["Referee"].astype(str).str.strip().str.lower().to_numpy(),
                       "real": (h["tar_h"] + h["tar_a"]).to_numpy(), "esp": eh + ea})
    return {"por_arbitro": df.groupby("arb")[["real", "esp"]].sum().join(df.groupby("arb").size().rename("n"))}


def factor_arbitro(mod, arbitro):
    a = mod.get("arbitros")
    if not arbitro or a is None:
        return 1.0, 0
    clave = arbitro.strip().lower()
    if clave not in a["por_arbitro"].index:
        return 1.0, 0
    fila = a["por_arbitro"].loc[clave]
    k = K_ARBITRO * (fila["esp"] / max(fila["n"], 1))  # K_ARBITRO partidos "promedio" de suavizado
    return float((fila["real"] + k) / (fila["esp"] + k)), int(fila["n"])


def ajustar_liga(hist: pd.DataFrame, hoy: date) -> dict | None:
    """Ajusta todos los sub-modelos de una liga con los partidos anteriores a 'hoy'."""
    hist = preparar(hist)
    if len(hist) < 30:
        return None
    mg = fuerzas(hist, hoy, "goles", "FTHG", "FTAG")
    if mg is None:
        return None
    mod = {"goles": mg, "corners": fuerzas(hist, hoy, "corners", "HC", "AC"),
           "tarjetas": fuerzas(hist, hoy, "tarjetas", "tar_h", "tar_a"),
           "tiros": fuerzas(hist, hoy, "tiros", "HST", "AST"), "rho": 0.0}
    mod["arbitros"] = _arbitros(hist, mod["tarjetas"])
    mod["xg"] = fuerzas(hist, hoy, "xg", "HxG", "AxG", minimo=100) if hist["HxG"].notna().mean() > 0.6 else None
    if mod["tiros"]:  # goles por tiro a puerta en la liga, para pasar tiros a goles
        t = mod["tiros"]
        mod["conv"] = (mg["H"] / t["H"], mg["A"] / t["A"])
    if DIXON_COLES:
        lh, la = goles_esperados_vec(mod, hist["HomeTeam"].to_numpy(), hist["AwayTeam"].to_numpy())
        mod["rho"] = _rho_dixon_coles(hist, pesos(hist["Date"], hoy, VIDA_MEDIA_DIAS["goles"]), lh, la)
    return mod


def _mezcla(mod, eh_g, ea_g, eh_t, ea_t, eh_x, ea_x):
    lh, la = eh_g, ea_g
    if mod.get("tiros") and PESO_TIROS:
        lh = (1 - PESO_TIROS) * lh + PESO_TIROS * eh_t * mod["conv"][0]
        la = (1 - PESO_TIROS) * la + PESO_TIROS * ea_t * mod["conv"][1]
    if mod.get("xg") and PESO_XG:
        lh = (1 - PESO_XG) * lh + PESO_XG * eh_x
        la = (1 - PESO_XG) * la + PESO_XG * ea_x
    return lh, la


def goles_esperados(mod, local, visita):
    eh_g, ea_g = esperado(mod["goles"], local, visita)
    eh_t, ea_t = esperado(mod["tiros"], local, visita) if mod.get("tiros") else (0, 0)
    eh_x, ea_x = esperado(mod["xg"], local, visita) if mod.get("xg") else (0, 0)
    return _mezcla(mod, eh_g, ea_g, eh_t, ea_t, eh_x, ea_x)


def goles_esperados_vec(mod, locales, visitas):
    eh_g, ea_g = esperado_vec(mod["goles"], locales, visitas)
    eh_t, ea_t = esperado_vec(mod["tiros"], locales, visitas) if mod.get("tiros") else (0, 0)
    eh_x, ea_x = esperado_vec(mod["xg"], locales, visitas) if mod.get("xg") else (0, 0)
    return _mezcla(mod, eh_g, ea_g, eh_t, ea_t, eh_x, ea_x)


def predecir(mod: dict, local: str, visita: str, arbitro: str = "", fila=None):
    """Devuelve (probabilidades por mercado, info del partido, cuotas del mercado)."""
    lh, la = goles_esperados(mod, local, visita)
    mk = cuotas_mercado(fila) if fila is not None else {}
    lam_mk = lambdas_mercado(mk, mod["rho"]) if (W_MERCADO and mk) else None
    if lam_mk:
        lh = (1 - W_MERCADO) * lh + W_MERCADO * lam_mk[0]
        la = (1 - W_MERCADO) * la + W_MERCADO * lam_mk[1]
    m = {"lam_h": lh, "lam_a": la, "rho": mod["rho"]}
    info = {"lam_h": lh, "lam_a": la, "ancla_mercado": bool(lam_mk), "arbitro": arbitro or "",
            "factor_arb": 1.0, "n_arb": 0}
    if mod.get("corners"):
        ch, ca = esperado(mod["corners"], local, visita)
        m.update(mu_corners=ch + ca, r_corners=mod["corners"]["r"])
        info["mu_corners"] = ch + ca
    if mod.get("tarjetas"):
        th, ta = esperado(mod["tarjetas"], local, visita)
        fa, n_arb = factor_arbitro(mod, arbitro)
        mu_t = (th + ta) * (fa if USAR_ARBITRO else 1.0)
        m.update(mu_tarjetas=mu_t, r_tarjetas=mod["tarjetas"]["r"])
        info.update(mu_tarjetas=mu_t, factor_arb=fa, n_arb=n_arb)
    info["equipo_nuevo"] = [t for t in (local, visita) if t not in mod["goles"]["f"]]
    return probabilidades(m), info, mk

"""Mercados: cómo se calcula su probabilidad, cómo se lee la cuota del mercado y cómo se resuelve con el resultado."""
import numpy as np
from scipy.optimize import least_squares
from scipy.stats import nbinom, poisson

from comun import num

LINEAS_GOLES = [1.5, 2.5, 3.5]
LINEAS_CORNERS = [7.5, 8.5, 9.5, 10.5, 11.5]
LINEAS_TARJETAS = [2.5, 3.5, 4.5, 5.5]
G = np.arange(0, 11)


def etiqueta(clave: str) -> str:
    fijas = {
        "1x2_local": "Gana local", "1x2_empate": "Empate", "1x2_visitante": "Gana visitante",
        "dc_1x": "Doble oportunidad 1X", "dc_x2": "Doble oportunidad X2", "dc_12": "Doble oportunidad 12",
        "ambos_si": "Ambos marcan: Sí", "ambos_no": "Ambos marcan: No",
    }
    if clave in fijas:
        return fijas[clave]
    fam, lado, linea = clave.split("_")
    nombre = {"goles": "Goles", "corners": "Córners", "tarjetas": "Tarjetas"}[fam]
    return f"{nombre}: {'más' if lado == 'mas' else 'menos'} de {linea}"


def familia(clave: str) -> str:
    """Familia para elegir 'una línea por familia y partido' y para los reportes."""
    if clave.startswith(("1x2", "dc")):
        return "resultado"
    if clave.startswith(("goles", "ambos")):
        return "goles"
    return clave.split("_")[0]


def grupo(clave: str) -> str:
    """Grupo de calibración: separa los lados (más/menos) porque un sesgo en la media los mueve al revés."""
    if clave.startswith(("1x2", "dc", "ambos")):
        return clave
    fam, lado, _ = clave.split("_")
    return f"{fam}_{lado}"


def _prob_conteo(mu: float, r: float | None, linea: float) -> float:
    """P(total > linea) con binomial negativa (o Poisson si no hay sobredispersión)."""
    k = int(np.floor(linea))
    if r is None:
        return float(poisson.sf(k, mu))
    return float(nbinom.sf(k, r, r / (r + mu)))


def matriz_goles(lh: float, la: float, rho: float = 0.0) -> np.ndarray:
    M = np.outer(poisson.pmf(G, lh), poisson.pmf(G, la))
    if rho:  # corrección Dixon-Coles para marcadores bajos (0-0, 1-0, 0-1, 1-1)
        M[0, 0] *= 1 - lh * la * rho
        M[0, 1] *= 1 + lh * rho
        M[1, 0] *= 1 + la * rho
        M[1, 1] *= 1 - rho
        M = np.clip(M, 0, None)
    return M / M.sum()


def probabilidades(m: dict) -> dict:
    """m: lam_h, lam_a, rho (opcional), mu_corners, r_corners, mu_tarjetas, r_tarjetas."""
    M = matriz_goles(m["lam_h"], m["lam_a"], m.get("rho", 0.0))
    total = np.add.outer(G, G)
    p = {
        "1x2_local": float(np.tril(M, -1).sum()),
        "1x2_empate": float(np.trace(M)),
        "1x2_visitante": float(np.triu(M, 1).sum()),
    }
    p["dc_1x"] = p["1x2_local"] + p["1x2_empate"]
    p["dc_x2"] = p["1x2_visitante"] + p["1x2_empate"]
    p["dc_12"] = p["1x2_local"] + p["1x2_visitante"]
    p["ambos_si"] = float(M[1:, 1:].sum())
    p["ambos_no"] = 1 - p["ambos_si"]
    for l in LINEAS_GOLES:
        mas = float(M[total > l].sum())
        p[f"goles_mas_{l}"], p[f"goles_menos_{l}"] = mas, 1 - mas
    if m.get("mu_corners"):
        for l in LINEAS_CORNERS:
            mas = _prob_conteo(m["mu_corners"], m["r_corners"], l)
            p[f"corners_mas_{l}"], p[f"corners_menos_{l}"] = mas, 1 - mas
    if m.get("mu_tarjetas"):
        for l in LINEAS_TARJETAS:
            mas = _prob_conteo(m["mu_tarjetas"], m["r_tarjetas"], l)
            p[f"tarjetas_mas_{l}"], p[f"tarjetas_menos_{l}"] = mas, 1 - mas
    return p


# ----------------------------------------------------------------------------- cuotas del mercado
def _devig(*cuotas):
    inv = [1 / c for c in cuotas]
    s = sum(inv)
    return [x / s for x in inv]


def cuotas_mercado(fila, cierre: bool = False) -> dict:
    """Probabilidades sin margen (devig proporcional) de 1X2, doble oportunidad y goles 2.5.

    Devuelve {mercado: (prob_sin_margen, cuota_media_o_None)}.
    cierre=True usa las cuotas de cierre (columnas con 'C': PSCH, AvgCH, PC>2.5, AvgC>2.5...).
    Prioridad: Pinnacle (el mercado más eficiente) y si no, el promedio de casas.
    """
    out = {}
    c = "C" if cierre else ""
    for pref in (f"PS{c}", f"Avg{c}", f"B365{c}"):
        h, d, a = (num(fila.get(f"{pref}{x}")) for x in "HDA")
        if h and d and a:
            ph, pd_, pa = _devig(h, d, a)
            ref = {k: num(fila.get(f"Avg{c}{x}")) for k, x in zip(("h", "d", "a"), "HDA")}
            out["1x2_local"] = (ph, ref["h"] or h)
            out["1x2_empate"] = (pd_, ref["d"] or d)
            out["1x2_visitante"] = (pa, ref["a"] or a)
            out["dc_1x"] = (ph + pd_, None)
            out["dc_x2"] = (pa + pd_, None)
            out["dc_12"] = (ph + pa, None)
            break
    for pref in (f"P{c}", f"Avg{c}", f"B365{c}"):
        o, u = num(fila.get(f"{pref}>2.5")), num(fila.get(f"{pref}<2.5"))
        if o and u:
            po, pu = _devig(o, u)
            out["goles_mas_2.5"] = (po, num(fila.get(f"Avg{c}>2.5")) or o)
            out["goles_menos_2.5"] = (pu, num(fila.get(f"Avg{c}<2.5")) or u)
            break
    return out


def lambdas_mercado(mk: dict, rho: float = 0.0):
    """Goles esperados (local, visita) que reproducen las cuotas del mercado de 1X2 y más/menos 2.5."""
    if not all(k in mk for k in ("1x2_local", "1x2_visitante", "goles_mas_2.5")):
        return None
    obj = np.array([mk["1x2_local"][0], mk["1x2_visitante"][0], mk["goles_mas_2.5"][0]])
    total = np.add.outer(G, G)

    def err(x):
        M = matriz_goles(np.exp(x[0]), np.exp(x[1]), rho)
        return np.array([np.tril(M, -1).sum(), np.triu(M, 1).sum(), M[total > 2.5].sum()]) - obj

    sol = least_squares(err, x0=np.log([1.5, 1.1]), bounds=(np.log(0.1), np.log(6)))
    return float(np.exp(sol.x[0])), float(np.exp(sol.x[1]))


# ----------------------------------------------------------------------------- resolución
def resultado(clave: str, fila) -> int | None:
    """1 si la selección se cumplió, 0 si no, None si faltan datos."""
    try:
        hg, ag = int(fila["FTHG"]), int(fila["FTAG"])
    except (TypeError, ValueError, KeyError):
        return None
    tabla = {
        "1x2_local": hg > ag, "1x2_empate": hg == ag, "1x2_visitante": hg < ag,
        "dc_1x": hg >= ag, "dc_x2": hg <= ag, "dc_12": hg != ag,
        "ambos_si": hg > 0 and ag > 0, "ambos_no": not (hg > 0 and ag > 0),
    }
    if clave in tabla:
        return int(tabla[clave])
    fam, lado, linea = clave.split("_")
    linea = float(linea)
    try:
        if fam == "goles":
            total = hg + ag
        elif fam == "corners":
            total = int(fila["HC"]) + int(fila["AC"])
        else:  # tarjetas: amarillas + rojas, 1 cada una
            total = int(fila["HY"]) + int(fila["AY"]) + int(fila["HR"]) + int(fila["AR"])
    except (TypeError, ValueError, KeyError):
        return None
    return int(total > linea) if lado == "mas" else int(total < linea)

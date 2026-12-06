"""Métricas (Brier, log loss) y calibración logística por grupo de mercado."""
import json

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from comun import REGISTRO

RUTA_CALIB = REGISTRO / "calibracion.json"
EPS = 1e-6
PENALIZACION = 30.0   # cuánto se resiste la calibración a alejarse de "no corregir" con pocos datos
N_MIN = 40            # mínimo de resultados de un grupo para calibrarlo


def logit(p):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def sigmoide(z):
    return 1 / (1 + np.exp(-z))


def ajustar(p, y, peso=None):
    """Ajusta p_cal = sigmoide(a + b*logit(p)) con penalización hacia a=0, b=1."""
    x, y = logit(p), np.asarray(y, float)
    peso = np.ones_like(x) if peso is None else np.asarray(peso, float)

    def costo(t):
        q = np.clip(sigmoide(t[0] + t[1] * x), EPS, 1 - EPS)
        ll = -np.sum(peso * (y * np.log(q) + (1 - y) * np.log(1 - q)))
        return ll + PENALIZACION * (t[0] ** 2 + (t[1] - 1) ** 2)

    t = minimize(costo, x0=[0.0, 1.0], method="L-BFGS-B", bounds=[(-1.5, 1.5), (0.5, 1.5)]).x
    return round(float(t[0]), 4), round(float(t[1]), 4)


def ajustar_todo(df: pd.DataFrame, col_peso: str | None = None) -> dict:
    out = {}
    for g, d in df.groupby("grupo"):
        if len(d) >= N_MIN:
            a, b = ajustar(d["prob_modelo"], d["resultado"], d[col_peso] if col_peso else None)
            out[g] = {"a": a, "b": b, "n": int(len(d))}
    return out


def cargar() -> dict:
    if RUTA_CALIB.exists():
        try:
            datos = json.loads(RUTA_CALIB.read_text())
            return {k: v for k, v in datos.items() if isinstance(v, dict)}
        except json.JSONDecodeError:
            pass
    return {}


def guardar(calib: dict):
    RUTA_CALIB.write_text(json.dumps(calib, indent=2, sort_keys=True))


def aplicar(p: float, grupo: str, calib: dict) -> float:
    c = calib.get(grupo)
    if not c:
        return float(p)
    return float(np.clip(sigmoide(c["a"] + c["b"] * logit(p)), 0.01, 0.99))


def metricas(y, p, base=None) -> dict:
    """base: tasa histórica de cada fila (p. ej. de su mercado y línea) para el Brier de referencia.
    Si no se da, la referencia es la tasa media de la muestra."""
    y, p = np.asarray(y, float), np.clip(np.asarray(p, float), EPS, 1 - EPS)
    brier = float(np.mean((p - y) ** 2))
    base = np.full_like(y, y.mean()) if base is None else np.asarray(base, float)
    ref = float(np.mean((base - y) ** 2))
    return {"n": len(y), "aciertos": float(y.mean()), "prob_media": float(p.mean()), "brier": brier,
            "brier_ref": ref, "skill": (1 - brier / ref) if ref > 0 else 0.0,
            "logloss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))}


def tabla_calibracion(y, p, cortes=(0.0, 0.3, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)):
    df = pd.DataFrame({"y": np.asarray(y, float), "p": np.asarray(p, float)})
    df["tramo"] = pd.cut(df["p"], list(cortes), right=False)
    filas = []
    for t, g in df.groupby("tramo", observed=True):
        filas.append((f"{t.left:.0%}-{t.right:.0%}", len(g), g["p"].mean(), g["y"].mean()))
    return filas

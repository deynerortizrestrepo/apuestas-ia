"""Utilidades compartidas: rutas, ligas, fechas, descarga y lectura de los CSV de football-data.co.uk."""
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parent.parent
DATOS = RAIZ / "datos"        # caché de CSV descargados (no se sube al repo)
REGISTRO = RAIZ / "registro"  # memoria del experimento (predicciones, candidatos, picks, calibración)
SALIDA = RAIZ / "salida"      # resúmenes diarios para Claude

BOGOTA, LONDRES = ZoneInfo("America/Bogota"), ZoneInfo("Europe/London")

# Ligas a seguir (códigos de football-data.co.uk). Quita o agrega las que quieras.
# Otros: E1 Championship, N1 Eredivisie, P1 Portugal, SC0 Escocia, B1 Bélgica, T1 Turquía, G1 Grecia.
LIGAS = {
    "E0": "Premier League",
    "SP1": "LaLiga",
    "I1": "Serie A",
    "D1": "Bundesliga",
    "F1": "Ligue 1",
}

BASE = "https://www.football-data.co.uk"
OFFLINE = os.environ.get("OFFLINE") == "1"  # solo para pruebas: usa la caché sin descargar
CABECERAS = {"User-Agent": "Mozilla/5.0 (proyecto academico de prediccion deportiva)"}


def hoy_bogota() -> date:
    """Fecha de hoy en Bogotá. Para pruebas se puede fijar con la variable FECHA_HOY=AAAA-MM-DD."""
    if os.environ.get("FECHA_HOY"):
        return date.fromisoformat(os.environ["FECHA_HOY"])
    return datetime.now(BOGOTA).date()


def ahora_bogota() -> datetime:
    return datetime.now(BOGOTA)


def codigo_temporada(d: date, atras: int = 0) -> str:
    """Temporada europea que contiene la fecha d. Ej.: dic-2026 -> '2627'."""
    inicio = d.year if d.month >= 7 else d.year - 1
    inicio -= atras
    return f"{inicio % 100:02d}{(inicio + 1) % 100:02d}"


def descargar(url: str, destino: Path, max_edad_horas: float = 6) -> Path | None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    fresco = destino.exists() and (time.time() - destino.stat().st_mtime) < max_edad_horas * 3600
    if OFFLINE or fresco:
        return destino if destino.exists() else None
    for intento in range(3):
        try:
            r = requests.get(url, headers=CABECERAS, timeout=60)
            if r.status_code == 404:
                break  # el archivo aún no existe (p. ej. temporada que no ha empezado)
            r.raise_for_status()
            destino.write_bytes(r.content)
            return destino
        except Exception as e:  # corte de red: reintenta
            ultimo_error = e
            time.sleep(5 * (intento + 1))
    else:
        print(f"[aviso] no se pudo descargar {url} ({ultimo_error})")
    if destino.exists():
        print(f"[aviso] uso la copia guardada de {destino.name}")
        return destino
    return None


def _fechas(serie: pd.Series) -> pd.Series:
    """football-data usa dd/mm/aaaa (a veces dd/mm/aa). También acepta aaaa-mm-dd."""
    s = serie.astype(str).str.strip()
    out = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
    for fmt in ("%d/%m/%y", "%Y-%m-%d"):
        falta = out.isna()
        if falta.any():
            out[falta] = pd.to_datetime(s[falta], format=fmt, errors="coerce")
    return out


def leer_csv(ruta: Path) -> pd.DataFrame:
    df = None
    for enc in ("utf-8-sig", "latin-1"):
        try:
            df = pd.read_csv(ruta, encoding=enc, on_bad_lines="skip", low_memory=False)
            break
        except UnicodeDecodeError:
            continue
        except pd.errors.EmptyDataError:
            return pd.DataFrame()
    if df is None:
        return pd.DataFrame()
    df.columns = [str(c).strip().lstrip("﻿") for c in df.columns]
    if "HomeTeam" not in df.columns:
        return pd.DataFrame()
    df = df.dropna(subset=["HomeTeam", "AwayTeam"]).copy()
    df["HomeTeam"] = df["HomeTeam"].astype(str).str.strip()
    df["AwayTeam"] = df["AwayTeam"].astype(str).str.strip()
    df["Date"] = _fechas(df["Date"])
    return df


def temporada(liga: str, cod: str, max_edad_horas: float = 6) -> pd.DataFrame:
    """Todos los partidos jugados de una temporada (con resultado)."""
    ruta = descargar(f"{BASE}/mmz4281/{cod}/{liga}.csv", DATOS / f"{cod}_{liga}.csv", max_edad_horas)
    if not ruta:
        return pd.DataFrame()
    df = leer_csv(ruta)
    if df.empty:
        return df
    df["FTHG"] = pd.to_numeric(df.get("FTHG"), errors="coerce")
    df["FTAG"] = pd.to_numeric(df.get("FTAG"), errors="coerce")
    df["Div"] = liga
    return df[df["Date"].notna() & df["FTHG"].notna()]


def historico(liga: str, hoy: date, temporadas: int = 2) -> pd.DataFrame:
    """Partidos jugados antes de 'hoy': temporada actual y la(s) anterior(es)."""
    partes = []
    for atras in range(temporadas):
        df = temporada(liga, codigo_temporada(hoy, atras), 6 if atras == 0 else 24 * 30)
        if not df.empty:
            partes.append(df)
    if not partes:
        return pd.DataFrame()
    df = pd.concat(partes, ignore_index=True)
    return df[df["Date"].dt.date < hoy].reset_index(drop=True)


def proximos_partidos() -> pd.DataFrame:
    ruta = descargar(f"{BASE}/fixtures.csv", DATOS / "fixtures.csv", max_edad_horas=2)
    return leer_csv(ruta) if ruta else pd.DataFrame()


def num(x):
    try:
        v = float(x)
        return v if v == v and v > 0 else None  # descarta NaN y ceros
    except (TypeError, ValueError):
        return None


def mes_de(fecha_iso: str) -> str:
    return fecha_iso[:7]


def manana(d: date) -> date:
    return d + timedelta(days=1)

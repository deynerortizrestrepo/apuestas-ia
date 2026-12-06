"""Registra picks, cuotas de cierre o árbitros a partir de un texto corto (sin editar CSV a mano).

Lo usa GitHub Actions cuando abres un "issue" con el enlace que te da Claude o cuando corres el flujo
a mano con un texto. También sirve en tu computador:

  python scripts/registrar.py picks   "2026-12-06,C1@1.30,C4@1.45"
  python scripts/registrar.py cierre  "2026-12-06,C1@1.25,C4@1.40"
  python scripts/registrar.py arbitro "2026-12-06;Real Madrid;Getafe;Mateu Lahoz"

Si no pones fecha, se usa la del último resumen. Formatos de pick aceptados: C1@1.30, C1 1.30, C1=1,30.
"""
import difflib
import os
import re
import sys
from datetime import date

import pandas as pd

from comun import REGISTRO, SALIDA

RE_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")
RE_PICK = re.compile(r"\b(C\d+)\s*[@:=\s]\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
mensajes = []


def decir(m):
    mensajes.append(m)
    print(m)


def fecha_por_defecto() -> str:
    ruta = SALIDA / "ultimo_resumen.txt"
    if ruta.exists():
        m = RE_FECHA.search(ruta.read_text().splitlines()[0])
        if m:
            return m.group(0)
    return date.today().isoformat()


def leer(ruta, columnas):
    if ruta.exists():
        return pd.read_csv(ruta, dtype=str).fillna("")
    return pd.DataFrame(columns=columnas)


def picks(texto: str, columna: str):
    m = RE_FECHA.search(texto)
    fecha = m.group(0) if m else fecha_por_defecto()
    pares = [(i.upper(), float(c.replace(",", "."))) for i, c in RE_PICK.findall(RE_FECHA.sub(" ", texto))]
    if not pares:
        decir("No encontré picks en el texto. Formato: 2026-12-06,C1@1.30,C4@1.45")
        return False
    cands = leer(REGISTRO / "candidatos.csv", ["fecha", "id"])
    validos = set(cands.loc[cands["fecha"] == fecha, "id"])
    if not validos:
        decir(f"✗ No hay candidatos registrados para el {fecha}. Revisa la fecha (debe ser la del RESUMEN).")
        return False
    ruta = REGISTRO / "picks.csv"
    df = leer(ruta, ["fecha", "id", "cuota_tomada", "cuota_cierre"])
    ok = 0
    for i, cuota in pares:
        if i not in validos:
            decir(f"✗ {i} no existe en los candidatos del {fecha}; lo ignoro.")
            continue
        if not 1.01 <= cuota <= 50:
            decir(f"✗ {i}: la cuota {cuota} no parece válida; la ignoro.")
            continue
        fila = (df["fecha"] == fecha) & (df["id"] == i)
        if columna == "cuota_cierre" and not fila.any():
            decir(f"✗ {i}: no está en tus picks del {fecha}, así que no le pongo cuota de cierre.")
            continue
        if fila.any():
            df.loc[fila, columna] = f"{cuota:.2f}"
        else:
            df.loc[len(df)] = {"fecha": fecha, "id": i, "cuota_tomada": f"{cuota:.2f}", "cuota_cierre": ""}
        ok += 1
        decir(f"✓ {fecha} {i} {columna.replace('_', ' ')} {cuota:.2f}")
    df.to_csv(ruta, index=False)
    if ok and columna == "cuota_tomada":
        tomadas = pd.to_numeric(df.loc[df["fecha"] == fecha, "cuota_tomada"], errors="coerce")
        decir(f"Combinada del {fecha}: {len(tomadas)} patas, cuota total {tomadas.prod():.2f}")
    return ok > 0


def arbitros(texto: str):
    ruta = REGISTRO / "arbitros_manual.csv"
    df = leer(ruta, ["fecha", "local", "visitante", "arbitro"])
    pred = REGISTRO / "predicciones"
    equipos = set()
    for r in pred.glob("*.csv") if pred.exists() else []:
        p = pd.read_csv(r, usecols=["local", "visitante"])
        equipos |= set(p["local"]) | set(p["visitante"])
    ok, fechas = 0, set()
    for linea in texto.replace("\r", "").split("\n"):
        partes = [p.strip() for p in re.split(r"[;|]", linea) if p.strip()]
        if not partes:
            continue
        fecha = partes.pop(0) if RE_FECHA.fullmatch(partes[0]) else fecha_por_defecto()
        if len(partes) != 3:
            decir(f"✗ No entendí '{linea}'. Formato: 2026-12-06;Local;Visitante;Árbitro")
            continue
        local, visita, arb = partes
        corregidos = []
        for nombre in (local, visita):
            if equipos and nombre not in equipos:
                sug = difflib.get_close_matches(nombre, equipos, n=1, cutoff=0.75)
                if sug:
                    decir(f"⚠ '{nombre}' no aparece en los datos; uso '{sug[0]}'.")
                    nombre = sug[0]
                else:
                    decir(f"⚠ '{nombre}' no aparece en los datos; escríbelo como sale en el resumen.")
            corregidos.append(nombre)
        local, visita = corregidos
        df = df[~((df["fecha"] == fecha) & (df["local"] == local) & (df["visitante"] == visita))]
        df.loc[len(df)] = {"fecha": fecha, "local": local, "visitante": visita, "arbitro": arb}
        fechas.add(fecha)
        ok += 1
        decir(f"✓ {fecha} {local} vs {visita}: {arb}")
    df.to_csv(ruta, index=False)
    if fechas:
        (SALIDA / "fecha_a_regenerar.txt").write_text(sorted(fechas)[-1])
    return ok > 0


def main():
    tipo = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("TIPO", "")).strip().lower()
    texto = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("TEXTO", "")
    SALIDA.mkdir(exist_ok=True)
    if tipo == "picks":
        ok = picks(texto, "cuota_tomada")
    elif tipo == "cierre":
        ok = picks(texto, "cuota_cierre")
    elif tipo in ("arbitro", "arbitros", "árbitro"):
        ok = arbitros(texto)
    else:
        decir(f"Tipo desconocido '{tipo}'. Usa picks, cierre o arbitro.")
        ok = False
    (SALIDA / "registro_log.txt").write_text("\n".join(mensajes) + "\n")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

"""Cómo se eligen las candidatas para la combinada entre todas las probabilidades del día."""

P_MIN, P_MAX = 0.60, 0.90   # rango de probabilidad que se considera para una combinada
P_OBJETIVO = 0.75           # por cada partido y familia se elige la línea más cercana a esto
EDGE_MIN = -0.03            # si hay cuota de mercado y el modelo queda >3 pts por debajo, se descarta
MAX_POR_PARTIDO = 2         # Claude elige luego una sola por partido; dejamos dos opciones
MAX_CANDIDATOS = 25
SKILL_MIN = 0.0             # grupos que en el backtest no superan a "adivinar la tasa media" se excluyen


def elegir_partido(filas: list[dict], fiabilidad: dict | None = None) -> list[dict]:
    """filas: una por mercado de UN partido, con 'mercado', 'familia', 'grupo', 'prob', 'prob_mercado'."""
    fiabilidad = fiabilidad or {}
    por_familia = {}
    for c in filas:
        p = c["prob"]
        if not (P_MIN <= p <= P_MAX):
            continue
        f = fiabilidad.get(c["grupo"])
        if f and f.get("n", 0) >= 300 and f.get("skill", 0) < SKILL_MIN:
            continue
        pm = c.get("prob_mercado")
        c["edge"] = round(p - pm, 4) if pm is not None and pm == pm else None
        if c["edge"] is not None and c["edge"] < EDGE_MIN:
            continue
        prev = por_familia.get(c["familia"])
        if prev is None or abs(p - P_OBJETIVO) < abs(prev["prob"] - P_OBJETIVO):
            por_familia[c["familia"]] = c
    elegidas = sorted(por_familia.values(), key=orden)
    return elegidas[:MAX_POR_PARTIDO]


def orden(c):
    """Primero las que tienen ventaja frente al mercado, luego las más cercanas al objetivo."""
    edge = c.get("edge")
    return (-(edge if edge and edge > 0 else 0), abs(c["prob"] - P_OBJETIVO))

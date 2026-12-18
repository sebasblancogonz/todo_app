"""Experimentos para responder a "¿cómo se mejora la estadística?".

  python research.py data/xau2017.npz --scale 3.2 --spread 0.20

1. Cota teórica y jugada audaz (Dubins-Savage) para la cuenta de 1,14 $.
2. Búsqueda de ventaja a menor frecuencia, con validación fuera de muestra.
3. Efecto noche/día del oro (Blose et al. 2018).
"""
import argparse

import numpy as np

from goldbot.backtest import Backtester, many_accounts
from goldbot.data import load_npz
from goldbot.strategy import Params

B0, TARGET = 1.14, 10.61


def bold(ts, bid, ask, runs):
    print(f"== 1. Probabilidad de llevar {B0} $ a {TARGET} $ ({runs} cuentas) ==")
    print(f"Cota sin ventaja ni costes (parada opcional): {100 * B0 / TARGET:.1f} %")
    mid = (bid + ask) / 2
    cases = [
        ("anuncio: muchas cestas de TP 0,30", (bid, ask), dict(tp=0.30, usd_per_position=0.8)),
        ("anuncio con spread 0", (mid, mid), dict(tp=0.30, usd_per_position=0.8)),
        ("audaz: 1 posición, una sola apuesta", (bid, ask), dict(tp=TARGET - B0, fixed_positions=1)),
        ("audaz: 3 posiciones, una sola apuesta", (bid, ask), dict(tp=(TARGET - B0) / 3, fixed_positions=3)),
    ]
    for name, (b, a), kw in cases:
        p = Params(mode="momentum", threshold=0.30, sl=0.0, max_hold_s=0, **kw)
        out = many_accounts(Backtester(ts, b, a, p), B0, TARGET, 30 * 86400, runs)
        print(f"  {name:40s} llegan {100 * out['objetivo'] / runs:5.1f} %   "
              f"balance final medio {out['balance_final_medio']:.2f} $")


def tstat(x):
    return x.mean() / (x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 2 else 0.0


def edge_search(ts, bid, ask):
    print("\n== 2. Búsqueda de ventaja (1 onza, PnL medio por operación en $) ==")
    print("   entrenamiento = 1ª mitad del año, validación = 2ª mitad")
    half = len(ts) // 2
    rows = []
    for mode in ("momentum", "reversal"):
        for look, thr in ((300, 2.0), (3600, 6.0), (14400, 12.0)):
            for dist in (5.0, 15.0):
                p = Params(mode=mode, lookback_s=look, threshold=thr, tp=dist, sl=dist,
                           max_hold_s=86400, cooldown_s=60, max_spread=1e9)
                bt = Backtester(ts, bid, ask, p)
                a = np.array([t["pnl"] for t in bt.run(1e6, 0, half).trades])
                b = np.array([t["pnl"] for t in bt.run(1e6, half).trades])
                rows.append((a.mean(), tstat(a), len(a), b.mean(), tstat(b), len(b), mode, look, dist))
    rows.sort(reverse=True)
    print("   modo      ventana  tp=sl | entren.: media   t     n | valid.: media   t     n")
    for am, at, an, bm, bt_, bn, mode, look, dist in rows:
        print(f"   {mode:9s} {look:6d}s {dist:5.0f} | {am:14.3f} {at:5.1f} {an:5d} | {bm:13.3f} {bt_:5.1f} {bn:5d}")
    print(f"   {len(rows)} variantes probadas: con tantas pruebas, |t| < 3 no es evidencia de nada.")


def overnight(ts, bid, ask):
    print("\n== 3. Efecto noche/día (sesión COMEX aprox. 13:20-18:30 UTC) ==")
    mid = (bid + ask) / 2
    spread = float(np.mean(ask - bid))
    days = np.arange(ts[0] // 86400, ts[-1] // 86400 + 1)
    px = lambda t: mid[np.minimum(np.searchsorted(ts, t), len(ts) - 1)]
    o, c = px(days * 86400 + 13 * 3600 + 1200), px(days * 86400 + 18 * 3600 + 1800)
    wd = ((days + 3) % 7) < 5  # lunes a viernes
    day = (c - o)[wd]
    night = (o[1:] - c[:-1])[wd[:-1] & wd[1:]]  # sin fines de semana
    for name, x in (("día (abrir 13:20, cerrar 18:30)", day), ("noche (18:30 -> 13:20)", night)):
        x = x[x != 0]
        print(f"   {name:32s} media {x.mean():+.2f} $/onza  t={tstat(x):+.1f}  n={len(x)}  "
              f"(spread por operación: {spread:.2f} $)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("data")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--spread", type=float)
    ap.add_argument("--runs", type=int, default=2000)
    a = ap.parse_args()
    data = load_npz(a.data, a.scale, a.spread)
    bold(*data, a.runs)
    edge_search(*data)
    overnight(*data)

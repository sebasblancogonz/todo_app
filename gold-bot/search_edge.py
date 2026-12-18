"""Busca una señal con >= 52 % de aciertos netos de spread, validada en años no vistos.

  python search_edge.py --train 2012 2013 2014 2015 --test 2016 2017 2018

Regla de juego: TP y SL a la misma distancia del precio de entrada, sin límite de
tiempo. Se compra al ask y se vende al bid, así que una señal sin información
acierta MENOS del 50 %. Superar el 52 % en años no vistos sería una ventaja real.
"""
import argparse

import numpy as np

from goldbot.backtest import Backtester
from goldbot.data import load_npz
from goldbot.strategy import Params

SCALE, SPREAD = 3.2, 0.20


def load(year):
    return load_npz(f"data/xau{year}.npz", SCALE, SPREAD)


def outcome(bt):
    """(aciertos, operaciones, pnl total) de una pasada completa."""
    pnl = np.array([t["pnl"] for t in bt.run(1e9).trades])
    return np.array([(pnl > 0).sum(), len(pnl), pnl.sum()])


def fmt(r):
    w, n, pnl = r
    if n == 0:
        return "    sin operaciones"
    rate = w / n
    z = (rate - 0.5) / (0.5 / np.sqrt(n))
    return f"{100 * rate:5.1f} %  z={z:+5.1f}  n={int(n):6d}  pnl/op={pnl / n:+.3f}"


def hour_dir(ts, hours_sign):
    """Entrada en la primera cotización de cada hora UTC indicada: {hora: +1/-1}."""
    d = np.zeros(len(ts), dtype=np.int8)
    hour = ts // 3600
    first = np.flatnonzero(np.diff(hour, prepend=hour[0] - 1))
    for i in first:
        d[i] = hours_sign.get(int(hour[i] % 24), 0)
    return d


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--train", nargs="+", default=["2012", "2013", "2014", "2015"])
    ap.add_argument("--test", nargs="+", default=["2016", "2017", "2018"])
    a = ap.parse_args()
    years = a.train + a.test

    # --- Familia A: momentum / reversión -------------------------------------------
    grid = [(m, L, k, X) for m in ("momentum", "reversal")
            for L in (60, 300, 1800, 7200, 28800) for k in (1.0, 2.5) for X in (3.0, 8.0, 20.0)]
    # --- Familia B: hora del día (largo en cada hora UTC) --------------------------
    hours = [(h, X) for h in range(24) for X in (5.0, 15.0)]
    resA = {y: {} for y in years}
    resB = {y: {} for y in years}
    sigma = None
    for y in years:
        ts, bid, ask = load(y)
        mid = (bid + ask) / 2
        if sigma is None:  # volatilidad a 60 s del primer año de entrenamiento
            sigma = float(np.std(np.diff(mid[::60])))
            print(f"Volatilidad de referencia a 60 s: {sigma:.2f} $")
        for g in grid:
            m, L, k, X = g
            p = Params(mode=m, lookback_s=L, threshold=k * sigma * np.sqrt(L / 60), tp=X, sl=X,
                       max_hold_s=0, cooldown_s=30, max_spread=1e9)
            resA[y][g] = outcome(Backtester(ts, bid, ask, p))
        for hx in hours:
            h, X = hx
            p = Params(tp=X, sl=X, max_hold_s=0, cooldown_s=0, max_spread=1e9)
            resB[y][hx] = outcome(Backtester(ts, bid, ask, p, hour_dir(ts, {h: 1})))
        print(f"  {y} hecho")

    agg = lambda res, key, ys: sum(res[y][key] for y in ys)
    rate = lambda r: r[0] / max(r[1], 1)

    print(f"\n== A. Momentum / reversión: {len(grid)} variantes ==")
    print(f"Las 8 mejores en entrenamiento ({'-'.join(a.train)}), con n >= 2000, y su validación ({'-'.join(a.test)}):")
    ranked = sorted((g for g in grid if agg(resA, g, a.train)[1] >= 2000),
                    key=lambda g: -rate(agg(resA, g, a.train)))
    for g in ranked[:8]:
        m, L, k, X = g
        print(f"  {m:9s} L={L:6d}s k={k:3.1f} tp=sl={X:4.0f} | entren. {fmt(agg(resA, g, a.train))}"
              f" | valid. {fmt(agg(resA, g, a.test))}")
    best_test = max(grid, key=lambda g: rate(agg(resA, g, a.test)) if agg(resA, g, a.test)[1] >= 2000 else 0)
    print(f"  (La mejor mirando la validación, que es hacer trampa: {best_test} -> {fmt(agg(resA, best_test, a.test))})")

    print("\n== B. Hora del día ==")
    for X in (5.0, 15.0):
        tr = {h: agg(resB, (h, X), a.train) for h in range(24)}
        # largo en las horas que ganaron en entrenamiento, corto en las que perdieron claramente
        sign = {h: (1 if rate(r) > 0.5 else -1) for h, r in tr.items() if abs(rate(r) - 0.5) > 0.02}
        longs = sorted(h for h, s in sign.items() if s > 0)
        shorts = sorted(h for h, s in sign.items() if s < 0)
        print(f"tp=sl={X:.0f}: horas UTC en largo {longs}, en corto {shorts}")
        tot_tr, tot_te = np.zeros(3), np.zeros(3)
        for y in years:
            ts, bid, ask = load(y)
            p = Params(tp=X, sl=X, max_hold_s=0, cooldown_s=0, max_spread=1e9)
            r = outcome(Backtester(ts, bid, ask, p, hour_dir(ts, sign)))
            if y in a.train:
                tot_tr += r
            else:
                tot_te += r
                print(f"    validación {y}: {fmt(r)}")
        print(f"  compuesto | entren. {fmt(tot_tr)} | valid. {fmt(tot_te)}")


if __name__ == "__main__":
    main()

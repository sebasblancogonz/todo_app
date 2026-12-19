"""Repite la búsqueda de señal sobre Bitcoin (opera 24/7, también en fin de semana).

  # 1. Datos: velas de 1 s de Binance (BTCUSDT), un zip por mes
  #    https://data.binance.vision/?prefix=data/spot/monthly/klines/BTCUSDT/1s/
  python search_crypto.py prepare carpeta_con_zips
  # 2. Búsqueda (entrena 2022-2023, valida 2024-2025)
  python search_crypto.py search --spread 0.02

Todo se mide en % del precio: se trabaja con 100*ln(precio), así que un TP de 0.4
es un 0,4 % sea cual sea el precio. --spread es el spread en % (0.02 = 2 puntos básicos).
Los datos son de Binance (sin bid/ask): el spread se supone fijo.
"""
import argparse
import glob
import re

import numpy as np
import pandas as pd

from goldbot.backtest import Backtester
from goldbot.strategy import Params


def prepare(folder):
    by_year = {}
    for f in sorted(glob.glob(f"{folder}/BTCUSDT-1s-*.zip")):
        by_year.setdefault(re.search(r"1s-(\d{4})", f).group(1), []).append(f)
    for year, files in by_year.items():
        ts, px = [], []
        for f in files:
            df = pd.read_csv(f, header=None, usecols=[0, 4])
            t = df[0].to_numpy("int64")
            ts.append(t // (1_000_000 if t[0] > 10**14 else 1000))  # µs desde 2025, antes ms
            px.append(df[4].to_numpy("float32"))
        np.savez_compressed(f"data/btc{year}.npz", ts=np.concatenate(ts), px=np.concatenate(px))
        print(f"{year}: {sum(map(len, ts)):,} segundos -> data/btc{year}.npz")


def load(year, spread):
    d = np.load(f"data/btc{year}.npz")
    x = 100 * np.log(d["px"].astype(float))
    return d["ts"], x - spread / 2, x + spread / 2


def outcome(bt):
    """[aciertos, n, pnl] total y solo de entradas en sábado o domingo."""
    tr = bt.run(1e9).trades
    pnl = np.array([t["pnl"] for t in tr])
    wk = np.array([((t["t_in"] // 86400) + 3) % 7 >= 5 for t in tr], dtype=bool)
    f = lambda p: np.array([(p > 0).sum(), len(p), p.sum()])
    return np.concatenate([f(pnl), f(pnl[wk])]) if len(pnl) else np.zeros(6)


def fmt(r):
    w, n, pnl = r
    if n == 0:
        return "sin operaciones"
    z = (w / n - 0.5) * 2 * np.sqrt(n)
    return f"{100 * w / n:5.1f} % z={z:+5.1f} n={int(n):6d} pnl/op={pnl / n:+.4f}%"


def search(a):
    years = a.train + a.test
    grid = [(m, L, k, xm) for m in ("momentum", "reversal") for L in (60, 300, 1800, 7200)
            for k in (1.0, 2.5, 4.0) for xm in (2.0, 4.0, 10.0)]
    res, sigma = {y: {} for y in years}, None
    for y in years:
        ts, bid, ask = load(y, a.spread)
        if sigma is None:
            sigma = float(np.std(np.diff(bid[::60])))
            print(f"Volatilidad a 60 s ({y}): {sigma:.3f} %   spread supuesto: {a.spread} %")
        for g in grid:
            m, L, k, xm = g
            p = Params(mode=m, lookback_s=L, threshold=k * sigma * np.sqrt(L / 60), tp=xm * sigma,
                       sl=xm * sigma, max_hold_s=0, cooldown_s=30, max_spread=1e9)
            res[y][g] = outcome(Backtester(ts, bid, ask, p))
        print(f"  {y} hecho", flush=True)
    agg = lambda g, ys: sum(res[y][g] for y in ys)
    rate = lambda r: r[0] / max(r[1], 1)
    ranked = sorted((g for g in grid if agg(g, a.train)[1] >= 2000), key=lambda g: -rate(agg(g, a.train)))
    print(f"\n{len(grid)} variantes. Las 8 mejores en entrenamiento ({'-'.join(a.train)}) y su validación ({'-'.join(a.test)}):")
    for g in ranked[:8]:
        m, L, k, xm = g
        tr, te = agg(g, a.train), agg(g, a.test)
        print(f"  {m:9s} L={L:5d}s mov>={k * sigma * np.sqrt(L / 60):.2f}% tp=sl={xm * sigma:.2f}%")
        print(f"      entren. {fmt(tr[:3])}\n      valid.  {fmt(te[:3])}\n      valid. solo fin de semana: {fmt(te[3:])}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare").add_argument("folder")
    s = sub.add_parser("search")
    s.add_argument("--spread", type=float, default=0.02)
    s.add_argument("--train", nargs="+", default=["2022", "2023"])
    s.add_argument("--test", nargs="+", default=["2024", "2025"])
    a = ap.parse_args()
    prepare(a.folder) if a.cmd == "prepare" else search(a)

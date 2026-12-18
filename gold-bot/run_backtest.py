"""Backtest de la cesta de scalping sobre oro.

  python run_backtest.py data/xau2017.npz --preset prudente
  python run_backtest.py data/xau2017.npz --preset anuncio --accounts 1000
  python run_backtest.py data/xau2017.npz --preset prudente --tp 1.0 --sl 0.5 --mode reversal

Cualquier parámetro de goldbot/strategy.py se puede sobrescribir con --nombre valor.
"""
import argparse
import dataclasses
import json
from pathlib import Path

import numpy as np

from goldbot.backtest import Backtester, many_accounts
from goldbot.data import load_npz
from goldbot.strategy import add_param_args, params_from_args

PRESETS = {
    # Lo que se ve en el anuncio: 1 USD, sin stop loss, más posiciones cuanto más balance.
    "anuncio": dict(balance=1.14, target=10.61,
                    params=dict(tp=0.30, sl=0.0, max_hold_s=0, usd_per_position=0.8,
                                threshold=0.30, leverage=0.0)),
    # La misma idea con gestión de riesgo: 1000 USD, una posición, stop loss.
    "prudente": dict(balance=1000.0, target=None,
                     params=dict(tp=0.50, sl=0.50, max_hold_s=900, fixed_positions=1,
                                 threshold=0.30, leverage=500.0, stopout_pct=50.0)),
}


def plot(res, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t = np.array([tr["t_out"] for tr in res.trades], dtype="datetime64[s]")
    bal = np.array([tr["balance"] for tr in res.trades])
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.plot(t, bal, lw=1, color="#2a6fdb")
    ax.axhline(res.start_balance, color="#888", lw=0.8, ls="--")
    ax.set_title(title)
    ax.set_ylabel("Balance (USD)")
    ax.grid(alpha=0.3)
    fig.autofmt_xdate()
    fig.tight_layout()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=130)
    print(f"Gráfico: {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("data", help=".npz generado con prepare_data.py")
    ap.add_argument("--preset", choices=PRESETS, default="prudente")
    ap.add_argument("--balance", type=float)
    ap.add_argument("--target", type=float, help="parar al alcanzar este balance")
    ap.add_argument("--scale", type=float, default=1.0,
                    help="multiplica los precios (p.ej. 3.2 lleva 2017 al nivel de 2026)")
    ap.add_argument("--spread", type=float, help="spread fijo en USD en vez del real")
    ap.add_argument("--accounts", type=int, default=0,
                    help="simular N cuentas que empiezan en momentos aleatorios")
    ap.add_argument("--hours", type=float, default=24,
                    help="con --accounts: horas máximas por cuenta")
    ap.add_argument("--out", default="out/equity.png")
    add_param_args(ap)
    a = ap.parse_args()

    preset = PRESETS[a.preset]
    p = params_from_args(a, preset["params"])
    balance = a.balance if a.balance is not None else preset["balance"]
    target = a.target if a.target is not None else preset["target"]

    ts, bid, ask = load_npz(a.data, a.scale, a.spread)
    d0, d1 = (np.datetime64(int(x), "s") for x in (ts[0], ts[-1]))
    print(f"Datos: {len(ts):,} cotizaciones, {d0} -> {d1}, "
          f"precio medio {bid.mean():.0f}, spread medio {np.mean(ask - bid):.2f}")
    print("Parámetros:", json.dumps(dataclasses.asdict(p)))
    bt = Backtester(ts, bid, ask, p)

    if a.accounts:
        out = many_accounts(bt, balance, target, a.hours * 3600, a.accounts)
        print(f"\n{a.accounts} cuentas de {balance} USD, objetivo {target} USD, máx. {a.hours} h:")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return

    res = bt.run(balance, target=target)
    print(json.dumps(res.stats(), indent=2, ensure_ascii=False))
    if res.trades:
        plot(res, a.out, f"Preset {a.preset} — {d0} a {d1}")


if __name__ == "__main__":
    main()

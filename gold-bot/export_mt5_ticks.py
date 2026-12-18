"""Exporta ticks de tu terminal MetaTrader 5 a CSV (Windows, con MT5 abierto).

  python export_mt5_ticks.py XAUUSDm 2026-11-01 2026-12-01 data/ticks.csv
  python prepare_data.py data/ticks.csv data/mi_broker.npz --format mt5
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import MetaTrader5 as mt5
import pandas as pd


def main(symbol, d_from, d_to, out):
    if not mt5.initialize():
        raise SystemExit(f"No se pudo conectar con MT5: {mt5.last_error()}")
    mt5.symbol_select(symbol, True)
    day = datetime.fromisoformat(d_from).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(d_to).replace(tzinfo=timezone.utc)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    first, total = True, 0
    while day < end:  # día a día para no agotar la memoria
        ticks = mt5.copy_ticks_range(symbol, day, day + timedelta(days=1), mt5.COPY_TICKS_INFO)
        if ticks is not None and len(ticks):
            df = pd.DataFrame(ticks)[["time", "bid", "ask"]]
            df.to_csv(out, mode="w" if first else "a", header=first, index=False)
            first, total = False, total + len(df)
        day += timedelta(days=1)
    mt5.shutdown()
    print(f"{total:,} ticks -> {out}")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])

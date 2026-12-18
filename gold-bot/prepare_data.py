"""Convierte ticks en CSV a data/<nombre>.npz (cotizaciones de 1 segundo).

  # Ticks reales de Dukascopy (un año por rama, ~2 GB):
  git clone --depth 1 -b XAUUSD-2017 https://github.com/FX-Data/FX-Data-XAUUSD-DS data/raw2017
  python prepare_data.py data/raw2017/XAUUSD data/xau2017.npz

  # Ticks de tu propio bróker, exportados con export_mt5_ticks.py:
  python prepare_data.py data/ticks.csv data/mi_broker.npz --format mt5
"""
import argparse

from goldbot.data import build_npz

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("src", help="CSV o directorio con CSV")
    ap.add_argument("out", help="fichero .npz de salida")
    ap.add_argument("--format", choices=["dukascopy", "mt5"], default="dukascopy")
    a = ap.parse_args()
    build_npz(a.src, a.out, a.format)

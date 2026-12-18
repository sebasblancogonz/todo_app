"""Carga de ticks y conversión a cotizaciones de 1 segundo (último bid/ask)."""
from pathlib import Path

import numpy as np
import pandas as pd


def _to_seconds(df: pd.DataFrame) -> pd.DataFrame:
    """df con columnas ts (segundos epoch), bid, ask -> último valor por segundo."""
    return df.groupby("ts", sort=True).last().reset_index()


def read_dukascopy_csv(path) -> pd.DataFrame:
    """CSV sin cabecera: 'YYYY.MM.DD HH:MM:SS.mmm,bid,ask,vol,vol' (hora UTC)."""
    df = pd.read_csv(path, header=None, usecols=[0, 1, 2], names=["time", "bid", "ask"])
    t = pd.to_datetime(df["time"], format="%Y.%m.%d %H:%M:%S.%f")
    df["ts"] = t.astype("datetime64[s]").astype("int64")
    return _to_seconds(df[["ts", "bid", "ask"]])


def read_mt5_csv(path) -> pd.DataFrame:
    """CSV de export_mt5_ticks.py: cabecera time,bid,ask con time en segundos epoch."""
    df = pd.read_csv(path)
    df["ts"] = df["time"].astype("int64")
    return _to_seconds(df[["ts", "bid", "ask"]])


def build_npz(src, out, fmt="dukascopy"):
    """Convierte un CSV o un directorio de CSV en un .npz compacto."""
    src = Path(src)
    files = sorted(src.rglob("*.csv")) if src.is_dir() else [src]
    if not files:
        raise SystemExit(f"No hay ficheros CSV en {src}")
    reader = read_dukascopy_csv if fmt == "dukascopy" else read_mt5_csv
    parts = []
    for i, f in enumerate(files, 1):
        if f.stat().st_size:
            parts.append(reader(f))
        if i % 500 == 0:
            print(f"  {i}/{len(files)} ficheros")
    df = _to_seconds(pd.concat(parts, ignore_index=True))
    bid, ask = df["bid"].to_numpy(float), df["ask"].to_numpy(float)
    # Algunos volcados de Dukascopy traen el oro dividido entre 100 (12.04 en vez de 1204).
    if np.median(bid) < 100:
        bid, ask = bid * 100, ask * 100
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, ts=df["ts"].to_numpy("int64"),
                        bid=bid.astype("float32"), ask=ask.astype("float32"))
    print(f"{len(df):,} cotizaciones -> {out}")


def load_npz(path, scale=1.0, spread=None):
    """Devuelve (ts, bid, ask).

    scale: multiplica los precios (para llevar datos antiguos al nivel de precio actual).
    spread: si se indica, sustituye el spread real por uno fijo alrededor del precio medio.
    """
    d = np.load(path)
    ts = d["ts"].astype("int64")
    bid, ask = d["bid"].astype(float) * scale, d["ask"].astype(float) * scale
    if spread is not None:
        mid = (bid + ask) / 2
        bid, ask = mid - spread / 2, mid + spread / 2
    return ts, bid, ask

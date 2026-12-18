"""Lógica de la estrategia, compartida por el backtest y el bot en vivo.

Estrategia "cesta de scalping" (lo que se ve en el anuncio):
  1. Sin posiciones abiertas, mira el momentum de los últimos `lookback_s` segundos.
  2. Abre de golpe N posiciones de `lot` lotes en esa dirección.
  3. Cierra todas cuando el precio avanza `tp` USD a favor, retrocede `sl` USD
     en contra, o pasan `max_hold_s` segundos.
"""
from dataclasses import dataclass

CONTRACT_OZ = 100.0  # 1 lote de XAUUSD = 100 onzas


@dataclass
class Params:
    # Señal
    mode: str = "momentum"        # momentum | reversal | buy | sell
    lookback_s: int = 60          # ventana del momentum, en segundos
    threshold: float = 0.30       # movimiento mínimo (USD) para entrar
    max_spread: float = 0.40      # no entrar si el spread es mayor (USD)
    # Salida (distancias en USD de precio, medidas desde el precio de entrada)
    tp: float = 0.50
    sl: float = 0.50              # 0 = sin stop loss (como en el anuncio)
    max_hold_s: int = 900         # 0 = sin límite de tiempo
    cooldown_s: int = 5           # pausa tras cerrar una cesta
    # Tamaño
    lot: float = 0.01
    usd_per_position: float = 0.0  # >0: una posición por cada X USD de balance
    fixed_positions: int = 1       # se usa si usd_per_position == 0
    max_positions: int = 20
    # Cuenta
    leverage: float = 0.0         # 0 = "ilimitado" (sin margen), p.ej. 2000 = 1:2000
    stopout_pct: float = 0.0      # nivel de margen (%) al que el bróker liquida

    @property
    def oz(self) -> float:
        """Onzas por posición."""
        return self.lot * CONTRACT_OZ


def direction(momentum: float, p: Params) -> int:
    """+1 comprar, -1 vender, 0 no hacer nada."""
    if p.mode == "buy":
        return 1
    if p.mode == "sell":
        return -1
    if abs(momentum) < p.threshold:
        return 0
    d = 1 if momentum > 0 else -1
    return d if p.mode == "momentum" else -d


def margin_per_position(price: float, p: Params) -> float:
    return p.oz * price / p.leverage if p.leverage > 0 else 0.0


def stopout_equity(n: int, price: float, p: Params) -> float:
    """Equity a la que el bróker cierra todo."""
    return n * margin_per_position(price, p) * p.stopout_pct / 100.0


def basket_size(balance: float, price: float, spread: float, p: Params) -> int:
    """Nº de posiciones a abrir; 0 si la cuenta ya no puede abrir ni una."""
    if p.usd_per_position > 0:
        n = int(balance / p.usd_per_position)
    else:
        n = p.fixed_positions
    n = max(1, min(n, p.max_positions))
    # Reducir hasta que haya margen libre y la cesta sobreviva al spread inicial.
    while n > 0:
        equity_at_open = balance - n * p.oz * spread
        if (equity_at_open > stopout_equity(n, price, p)
                and balance >= n * margin_per_position(price, p)):
            return n
        n -= 1
    return 0


def exit_levels(side: int, entry: float, p: Params):
    """(tp, sl) como precios absolutos; sl es None si no hay stop loss."""
    tp = entry + side * p.tp
    sl = entry - side * p.sl if p.sl > 0 else None
    return tp, sl


def add_param_args(ap):
    """Añade un --flag por cada campo de Params a un argparse.ArgumentParser."""
    import dataclasses
    for f in dataclasses.fields(Params):
        ap.add_argument(f"--{f.name}", type=type(f.default))


def params_from_args(args, base: dict) -> Params:
    import dataclasses
    kw = dict(base)
    kw.update({f.name: getattr(args, f.name) for f in dataclasses.fields(Params)
               if getattr(args, f.name) is not None})
    return Params(**kw)

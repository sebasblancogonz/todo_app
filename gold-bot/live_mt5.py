"""Bot en vivo sobre MetaTrader 5. SOLO funciona en cuentas DEMO.

Requisitos: Windows, terminal MT5 abierto con la cuenta demo iniciada,
"Algo Trading" activado y `pip install MetaTrader5`.

  python live_mt5.py --symbol XAUUSDm --dry-run     # solo registra señales
  python live_mt5.py --symbol XAUUSDm               # opera en la demo
  python live_mt5.py --symbol XAUUSDm --preset reversion30
  python live_mt5.py --symbol XAUUSDm --preset basico --tp 2 --sl 2

Presets:
  reversion    (por defecto) ir en contra de un movimiento >= 10,7 $ en 5 min, TP = SL = 8 $
  reversion30  lo mismo con un movimiento >= 26 $ en 30 min (menos operaciones)
  basico       momentum de 60 s, la cesta de scalping original

Los umbrales están calibrados para el oro en torno a 4000 $; si el precio está
lejos de ahí, escálalos en proporción con --threshold, --tp y --sl.

Usa la misma lógica (goldbot/strategy.py) y los mismos parámetros que el backtest.
El TP y el SL se envían al bróker con cada orden, así que siguen activos aunque
el script se caiga. Ctrl+C cierra las posiciones del bot y termina.

Cada señal se guarda en un CSV (--log) con el spread de ese instante, también
las que se descartan por spread alto: es el dato que decide si la reversión
funciona con tu bróker.
"""
import argparse
import csv
import time
from collections import deque
from pathlib import Path

import MetaTrader5 as mt5

from goldbot.strategy import (add_param_args, basket_size, direction, exit_levels,
                              params_from_args)

MAGIC = 20261218  # identifica las órdenes de este bot
PRESETS = {
    "reversion": dict(mode="reversal", lookback_s=300, threshold=10.7, tp=8.0, sl=8.0,
                      max_hold_s=0, cooldown_s=30, fixed_positions=1, max_spread=0.40),
    "reversion30": dict(mode="reversal", lookback_s=1800, threshold=26.0, tp=8.0, sl=8.0,
                        max_hold_s=0, cooldown_s=30, fixed_positions=1, max_spread=0.40),
    "basico": dict(mode="momentum", lookback_s=60, threshold=0.30, tp=0.50, sl=0.50,
                   max_hold_s=900, fixed_positions=1),
}
LOG_FIELDS = ["hora", "evento", "lado", "precio", "spread", "movimiento", "posiciones",
              "resultado", "balance"]


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


class CsvLog:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            with self.path.open("w", newline="") as f:
                csv.writer(f).writerow(LOG_FIELDS)

    def write(self, **row):
        row["hora"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with self.path.open("a", newline="") as f:
            csv.writer(f).writerow([row.get(k, "") for k in LOG_FIELDS])


def my_positions(symbol):
    return [x for x in (mt5.positions_get(symbol=symbol) or []) if x.magic == MAGIC]


def filling_mode(symbol):
    mode = mt5.symbol_info(symbol).filling_mode
    if mode & 2:
        return mt5.ORDER_FILLING_IOC
    if mode & 1:
        return mt5.ORDER_FILLING_FOK
    return mt5.ORDER_FILLING_RETURN


def send(symbol, side, volume, sl=0.0, tp=0.0, position=None):
    tick = mt5.symbol_info_tick(symbol)
    req = dict(action=mt5.TRADE_ACTION_DEAL, symbol=symbol, volume=volume,
               type=mt5.ORDER_TYPE_BUY if side > 0 else mt5.ORDER_TYPE_SELL,
               price=tick.ask if side > 0 else tick.bid, sl=sl, tp=tp,
               deviation=30, magic=MAGIC, comment="goldbot",
               type_time=mt5.ORDER_TIME_GTC, type_filling=filling_mode(symbol))
    if position is not None:
        req["position"] = position
    r = mt5.order_send(req)
    ok = r is not None and r.retcode == mt5.TRADE_RETCODE_DONE
    if not ok:
        log(f"  orden rechazada: {r.retcode if r else mt5.last_error()} {getattr(r, 'comment', '')}")
    return ok


def close_all(symbol):
    for pos in my_positions(symbol):
        side = -1 if pos.type == mt5.POSITION_TYPE_BUY else 1
        send(symbol, side, pos.volume, position=pos.ticket)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--symbol", default="XAUUSDm")
    ap.add_argument("--preset", choices=PRESETS, default="reversion")
    ap.add_argument("--dry-run", action="store_true", help="no envía órdenes")
    ap.add_argument("--max-loss", type=float, default=0.2,
                    help="parar si el balance cae esta fracción desde el inicio (0.2 = 20%%)")
    ap.add_argument("--log", default="out/live_log.csv", help="CSV con señales y resultados")
    add_param_args(ap)
    a = ap.parse_args(argv)
    p = params_from_args(a, PRESETS[a.preset])

    if not mt5.initialize():
        raise SystemExit(f"No se pudo conectar con MT5: {mt5.last_error()}")
    acc = mt5.account_info()
    if acc.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        mt5.shutdown()
        raise SystemExit("Esta cuenta NO es demo. El bot se niega a operar con dinero real.")
    if not mt5.symbol_select(a.symbol, True):
        raise SystemExit(f"Símbolo {a.symbol} no disponible en este bróker.")
    info = mt5.symbol_info(a.symbol)
    if p.lot < info.volume_min:
        raise SystemExit(f"Lote mínimo de {a.symbol}: {info.volume_min}")
    start_balance = last_balance = acc.balance
    out = CsvLog(a.log)
    log(f"Cuenta demo {acc.login} ({acc.server}), balance {start_balance:.2f} {acc.currency}, "
        f"apalancamiento 1:{acc.leverage}")
    log(f"Preset {a.preset}: {p}")
    log(f"Registro en {a.log}. Esperando {p.lookback_s} s de precios antes de la primera señal...")

    mids = deque()          # (hora local, precio medio)
    opened_at = None        # hora local de apertura de la cesta actual
    next_entry = 0.0
    wins = closed = 0
    try:
        while True:
            time.sleep(0.25)
            tick = mt5.symbol_info_tick(a.symbol)
            if tick is None or tick.bid <= 0:
                continue
            now = time.time()
            mids.append((now, (tick.bid + tick.ask) / 2))
            while mids[0][0] < now - p.lookback_s:
                mids.popleft()

            if my_positions(a.symbol):
                if p.max_hold_s and opened_at and now - opened_at > p.max_hold_s:
                    log("Tiempo máximo agotado: cierro la cesta")
                    close_all(a.symbol)
                continue

            if opened_at is not None:  # la cesta se acaba de cerrar
                bal = mt5.account_info().balance
                pnl = bal - last_balance
                closed += 1
                wins += pnl > 0
                log(f"Cesta cerrada: {pnl:+.2f}. Balance {bal:.2f} ({bal - start_balance:+.2f}). "
                    f"Aciertos {wins}/{closed} ({100 * wins / closed:.0f} %)")
                out.write(evento="cierre", resultado=f"{pnl:.2f}", balance=f"{bal:.2f}")
                opened_at, next_entry, last_balance = None, now + p.cooldown_s, bal
                if bal <= start_balance * (1 - a.max_loss):
                    log("Límite de pérdida alcanzado: paro.")
                    break

            window_full = now - mids[0][0] >= p.lookback_s * 0.9
            if now < next_entry or not window_full:
                continue
            move = mids[-1][1] - mids[0][1]
            side = direction(move, p)
            if side == 0:
                continue
            spread = tick.ask - tick.bid
            entry = tick.ask if side > 0 else tick.bid
            name = "COMPRA" if side > 0 else "VENTA"
            row = dict(lado=name, precio=f"{entry:.3f}", spread=f"{spread:.3f}", movimiento=f"{move:+.2f}")
            if spread > p.max_spread:
                log(f"Señal de {name} descartada: spread {spread:.2f} > {p.max_spread:.2f}")
                out.write(evento="descartada_spread", **row)
                next_entry = now + 10
                continue
            n = basket_size(mt5.account_info().balance, entry, spread, p)
            if n == 0:
                log("Balance insuficiente para abrir una posición: paro.")
                break
            tp, sl = exit_levels(side, entry, p)
            tp = round(tp, info.digits)
            sl = round(sl, info.digits) if sl is not None else 0.0
            log(f"{name} x{n} a {entry:.3f} (movimiento {move:+.2f}, spread {spread:.2f})  "
                f"tp {tp}  sl {sl or '-'}")
            if a.dry_run:
                out.write(evento="señal_simulada", posiciones=n, **row)
                next_entry = now + max(p.cooldown_s, 30)
                continue
            sent = sum(send(a.symbol, side, p.lot, sl=sl, tp=tp) for _ in range(n))
            if sent:
                opened_at = now
                out.write(evento="apertura", posiciones=sent, **row)
            else:
                out.write(evento="orden_rechazada", **row)
                next_entry = now + 30
    except KeyboardInterrupt:
        log("Interrumpido: cierro las posiciones del bot")
        close_all(a.symbol)
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()

"""Motor de backtest sobre cotizaciones bid/ask de 1 segundo.

Avanza operación a operación (no tick a tick): para cada cesta busca con numpy
el primer instante en que el precio toca el TP, el SL, el stop-out del bróker o
se agota el tiempo. Compra al ask y vende al bid, así que el spread se paga siempre.
"""
from dataclasses import dataclass, field

import numpy as np

from .strategy import Params, basket_size, exit_levels, stopout_equity


@dataclass
class Result:
    start_balance: float
    balance: float
    burned: bool = False
    hit_target: bool = False
    trades: list = field(default_factory=list)  # dicts

    def stats(self) -> dict:
        pnl = np.array([t["pnl"] for t in self.trades])
        eq = self.start_balance + np.cumsum(pnl) if len(pnl) else np.array([self.start_balance])
        peak = np.maximum.accumulate(np.concatenate([[self.start_balance], eq]))[1:] if len(pnl) else eq
        wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
        reasons = {}
        for t in self.trades:
            reasons[t["reason"]] = reasons.get(t["reason"], 0) + 1
        return {
            "operaciones": len(pnl),
            "balance_inicial": round(self.start_balance, 2),
            "balance_final": round(self.balance, 2),
            "resultado_neto": round(self.balance - self.start_balance, 2),
            "pct_ganadoras": round(100 * len(wins) / len(pnl), 1) if len(pnl) else 0.0,
            "ganancia_media": round(wins.mean(), 3) if len(wins) else 0.0,
            "perdida_media": round(losses.mean(), 3) if len(losses) else 0.0,
            "profit_factor": round(wins.sum() / -losses.sum(), 2) if losses.sum() < 0 else float("inf"),
            "max_drawdown": round(float((peak - eq).max()), 2) if len(pnl) else 0.0,
            "cuenta_quemada": self.burned,
            "salidas": reasons,
        }


class Backtester:
    def __init__(self, ts, bid, ask, p: Params, direction=None):
        """direction: array opcional (+1/-1/0 por cotización) que sustituye a la
        señal de momentum; permite probar cualquier señal con el mismo motor."""
        self.ts, self.bid, self.ask, self.p = ts, bid, ask, p
        if direction is not None:
            self.dir = np.asarray(direction, dtype=np.int8)
            self.entries = np.flatnonzero(self.dir)
            return
        mid = (bid + ask) / 2
        past = np.searchsorted(ts, ts - p.lookback_s, side="left")
        mom = mid - mid[past]
        # Sin señal si la ventana cruza un hueco (cierre diario / fin de semana).
        stale = (ts - ts[past]) > 2 * p.lookback_s
        if p.mode == "buy":
            d = np.ones(len(ts), dtype=np.int8)
        elif p.mode == "sell":
            d = -np.ones(len(ts), dtype=np.int8)
        else:
            d = np.where(mom >= p.threshold, 1, np.where(mom <= -p.threshold, -1, 0)).astype(np.int8)
            if p.mode == "reversal":
                d = -d
            d[stale] = 0
        d[(ask - bid) > p.max_spread] = 0
        self.dir = d
        self.entries = np.flatnonzero(d)

    def _first_exit(self, px, start, lo, hi, t_end):
        """Primer índice >= start con px <= lo, px >= hi o ts >= t_end."""
        n, i, step = len(px), start, 256
        ts = self.ts
        while i < n:
            j = min(i + step, n)
            hit = (px[i:j] <= lo) | (px[i:j] >= hi) | (ts[i:j] >= t_end)
            if hit.any():
                return i + int(hit.argmax())
            i, step = j, min(step * 2, 1 << 16)
        return n - 1

    def run(self, balance, start=0, end=None, target=None, max_seconds=None) -> Result:
        """Simula desde el índice `start`. Para si la cuenta se quema, si alcanza
        `target` de balance o si pasan `max_seconds` desde el inicio."""
        p, ts, bid, ask = self.p, self.ts, self.bid, self.ask
        end = len(ts) - 1 if end is None else end
        t_stop = ts[start] + max_seconds if max_seconds else np.inf
        res = Result(balance, balance)
        t_next = ts[start]
        k = np.searchsorted(self.entries, start)
        while k < len(self.entries):
            i = int(self.entries[k])
            if i >= end or ts[i] >= t_stop:
                break
            side = int(self.dir[i])
            entry = ask[i] if side > 0 else bid[i]
            n = basket_size(balance, entry, ask[i] - bid[i], p)
            if n == 0:
                res.burned = True
                break
            tp, sl = exit_levels(side, entry, p)
            # Precio al que la equity cae al nivel de stop-out del bróker.
            so = entry - side * (balance - stopout_equity(n, entry, p)) / (n * p.oz)
            t_end = ts[i] + p.max_hold_s if p.max_hold_s else np.inf
            if side > 0:
                lo = so if sl is None else max(so, sl)
                j = self._first_exit(bid, i + 1, lo, tp, t_end)
                exit_px = bid[j]
                reason = "tp" if exit_px >= tp else ("stopout" if exit_px <= so else
                                                     "sl" if exit_px <= lo else "tiempo")
            else:
                hi = so if sl is None else min(so, sl)
                j = self._first_exit(ask, i + 1, tp, hi, t_end)
                exit_px = ask[j]
                reason = "tp" if exit_px <= tp else ("stopout" if exit_px >= so else
                                                     "sl" if exit_px >= hi else "tiempo")
            pnl = n * p.oz * side * (exit_px - entry)
            pnl = max(pnl, -balance)  # protección de saldo negativo
            balance += pnl
            res.trades.append(dict(t_in=int(ts[i]), t_out=int(ts[j]), side=side, n=n,
                                   entry=float(entry), exit=float(exit_px), pnl=float(pnl),
                                   reason=reason, balance=float(balance)))
            if target is not None and balance >= target:
                res.hit_target = True
                break
            k = np.searchsorted(self.entries, np.searchsorted(ts, ts[j] + p.cooldown_s))
        res.balance = balance
        return res


def many_accounts(bt: Backtester, balance, target, max_seconds, runs=1000, seed=0):
    """Abre `runs` cuentas en momentos aleatorios y cuenta cuántas llegan a
    `target` y cuántas se queman antes de `max_seconds`."""
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, len(bt.ts) - 1, size=runs)
    out = {"objetivo": 0, "quemada": 0, "ni_una_ni_otra": 0}
    finals = []
    for s in starts:
        r = bt.run(balance, start=int(s), target=target, max_seconds=max_seconds)
        key = "objetivo" if r.hit_target else "quemada" if r.burned else "ni_una_ni_otra"
        out[key] += 1
        finals.append(r.balance)
    out["balance_final_medio"] = round(float(np.mean(finals)), 2)
    out["balance_final_mediano"] = round(float(np.median(finals)), 2)
    return out

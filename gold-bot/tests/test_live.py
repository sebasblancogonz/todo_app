"""Prueba el bucle de live_mt5.py contra un MetaTrader 5 simulado."""
import csv
import sys
import types
from types import SimpleNamespace as NS

import pytest


class FakeMT5(types.ModuleType):
    """Imita lo justo de la API: un tick por segundo, TP/SL ejecutados por el 'bróker'."""
    TRADE_ACTION_DEAL, ORDER_TYPE_BUY, ORDER_TYPE_SELL = 1, 0, 1
    POSITION_TYPE_BUY, POSITION_TYPE_SELL = 0, 1
    ORDER_TIME_GTC, ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN = 0, 1, 0, 2
    TRADE_RETCODE_DONE, ACCOUNT_TRADE_MODE_DEMO, ACCOUNT_TRADE_MODE_REAL = 10009, 0, 2

    def __init__(self, mids, spread=0.2, trade_mode=0):
        super().__init__("MetaTrader5")
        self.mids, self.spread, self.trade_mode = mids, spread, trade_mode
        self.i, self.now, self.balance, self.positions, self.orders = -1, 1_000_000.0, 100.0, [], []

    # --- reloj: cada sleep avanza un segundo y un tick -------------------------
    def sleep(self, _):
        self.now += 1
        self.i += 1
        if self.i >= len(self.mids):
            raise KeyboardInterrupt
        bid, ask = self._quote()
        for pos in list(self.positions):
            px = bid if pos.type == self.POSITION_TYPE_BUY else ask
            sign = 1 if pos.type == self.POSITION_TYPE_BUY else -1
            if (pos.tp and sign * (px - pos.tp) >= 0) or (pos.sl and sign * (px - pos.sl) <= 0):
                self._close(pos, px)

    def _quote(self):
        m = self.mids[self.i]
        return m - self.spread / 2, m + self.spread / 2

    def _close(self, pos, px):
        sign = 1 if pos.type == self.POSITION_TYPE_BUY else -1
        self.balance += sign * (px - pos.price_open) * pos.volume * 100
        self.positions.remove(pos)

    # --- API ---------------------------------------------------------------------
    def initialize(self): return True
    def shutdown(self): pass
    def last_error(self): return (0, "")
    def symbol_select(self, s, on): return True
    def account_info(self):
        return NS(trade_mode=self.trade_mode, balance=self.balance, login=1, server="Demo",
                  currency="USD", leverage=2000)
    def symbol_info(self, s): return NS(filling_mode=2, volume_min=0.01, digits=3)
    def symbol_info_tick(self, s):
        bid, ask = self._quote()
        return NS(bid=bid, ask=ask)
    def positions_get(self, symbol=None): return tuple(self.positions)
    def order_send(self, req):
        self.orders.append(req)
        if "position" in req:
            pos = next(p for p in self.positions if p.ticket == req["position"])
            self._close(pos, req["price"])
        else:
            self.positions.append(NS(ticket=len(self.orders), magic=req["magic"], type=req["type"],
                                     volume=req["volume"], price_open=req["price"],
                                     sl=req["sl"], tp=req["tp"]))
        return NS(retcode=self.TRADE_RETCODE_DONE, comment="")


def run_bot(monkeypatch, tmp_path, fake, *args):
    monkeypatch.setitem(sys.modules, "MetaTrader5", fake)
    sys.modules.pop("live_mt5", None)
    import live_mt5
    monkeypatch.setattr(live_mt5.time, "sleep", fake.sleep)
    monkeypatch.setattr(live_mt5.time, "time", lambda: fake.now)
    log = tmp_path / "log.csv"
    live_mt5.main(["--log", str(log), *args])
    return list(csv.DictReader(log.open()))


def spike_then_revert():
    # 400 s planos, sube 12 $ en 60 s y luego devuelve 10 $
    up = [4000 + 0.2 * k for k in range(1, 61)]
    down = [4012 - 0.1 * k for k in range(1, 101)]
    return [4000.0] * 400 + up + down + [4002.0] * 50


def test_reversion_sells_the_spike_and_takes_profit(monkeypatch, tmp_path):
    fake = FakeMT5(spike_then_revert())
    rows = run_bot(monkeypatch, tmp_path, fake)
    opens = [r for r in rows if r["evento"] == "apertura"]
    assert len(opens) == 1 and opens[0]["lado"] == "VENTA"
    order = fake.orders[0]
    assert order["type"] == fake.ORDER_TYPE_SELL
    assert order["tp"] == pytest.approx(order["price"] - 8)
    assert order["sl"] == pytest.approx(order["price"] + 8)
    closes = [r for r in rows if r["evento"] == "cierre"]
    assert float(closes[0]["resultado"]) == pytest.approx(8.0, abs=0.15)  # 1 onza x 8 $
    assert not fake.positions


def test_wide_spread_signal_is_logged_not_traded(monkeypatch, tmp_path):
    fake = FakeMT5(spike_then_revert(), spread=0.9)
    rows = run_bot(monkeypatch, tmp_path, fake)
    assert not fake.orders
    assert rows and all(r["evento"] == "descartada_spread" for r in rows)
    assert rows[0]["spread"] == "0.900"


def test_dry_run_sends_nothing(monkeypatch, tmp_path):
    fake = FakeMT5(spike_then_revert())
    rows = run_bot(monkeypatch, tmp_path, fake, "--dry-run")
    assert not fake.orders
    assert rows[0]["evento"] == "señal_simulada"


def test_refuses_real_account(monkeypatch, tmp_path):
    fake = FakeMT5([4000.0] * 10, trade_mode=FakeMT5.ACCOUNT_TRADE_MODE_REAL)
    with pytest.raises(SystemExit, match="NO es demo"):
        run_bot(monkeypatch, tmp_path, fake)
    assert not fake.orders

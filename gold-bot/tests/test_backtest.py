import numpy as np
import pytest

from goldbot.backtest import Backtester
from goldbot.strategy import Params, basket_size, direction


def series(mids, spread=0.2):
    mids = np.asarray(mids, float)
    return np.arange(len(mids), dtype="int64"), mids - spread / 2, mids + spread / 2


def run(mids, balance, **kw):
    p = Params(**{"mode": "buy", "max_hold_s": 0, "cooldown_s": 10_000, **kw})
    return Backtester(*series(mids), p).run(balance)


def test_take_profit_pays_the_spread():
    # Compra al ask (1000.1); el bid tiene que llegar a 1000.6 -> mid 1000.7
    res = run(np.arange(1000, 1002, 0.1), 100, tp=0.5, sl=0.5)
    t = res.trades[0]
    assert t["reason"] == "tp"
    assert t["entry"] == pytest.approx(1000.1)
    assert t["exit"] == pytest.approx(1000.6)
    assert t["pnl"] == pytest.approx(0.5)  # 1 posición de 0.01 lotes = 1 onza
    assert res.balance == pytest.approx(100.5)


def test_stop_loss():
    res = run(np.arange(1000, 998, -0.1), 100, tp=0.5, sl=0.5, fixed_positions=3)
    t = res.trades[0]
    assert t["reason"] == "sl"
    assert t["pnl"] == pytest.approx(-1.5)


def test_short_side():
    res = run(np.arange(1000, 998, -0.1), 100, mode="sell", tp=0.5, sl=0.5)
    assert res.trades[0]["reason"] == "tp"
    assert res.trades[0]["pnl"] == pytest.approx(0.5)


def test_no_stop_loss_burns_small_account():
    res = run(np.arange(1000, 990, -0.1), 1.14, tp=0.3, sl=0.0)
    assert res.trades[0]["reason"] == "stopout"
    assert res.balance == pytest.approx(0.0, abs=0.11)
    assert res.balance >= 0


def test_time_exit():
    res = run([1000.0] * 100, 100, tp=0.5, sl=0.5, max_hold_s=20)
    t = res.trades[0]
    assert t["reason"] == "tiempo"
    assert t["t_out"] - t["t_in"] == 20
    assert t["pnl"] == pytest.approx(-0.2)  # solo el spread


def test_momentum_signal_and_no_lookahead():
    mids = [1000.0] * 50 + list(np.arange(1000, 1003, 0.1))
    p = Params(mode="momentum", lookback_s=5, threshold=0.4, tp=0.5, sl=0.5, cooldown_s=10_000)
    res = Backtester(*series(mids), p).run(100)
    t = res.trades[0]
    assert t["side"] == 1
    assert t["t_in"] == 54  # primer segundo en que el mid ha subido 0.4 en 5 s
    assert t["t_out"] > t["t_in"]


def test_basket_size_and_direction():
    p = Params(usd_per_position=0.8, max_positions=20)
    assert basket_size(1.14, 4000, 0.2, p) == 1
    assert basket_size(7.6, 4000, 0.2, p) == 9
    assert basket_size(0.15, 4000, 0.2, p) == 0  # no cubre ni el spread
    lev = Params(fixed_positions=5, leverage=100)  # margen 40 USD por posición
    assert basket_size(100, 4000, 0.2, lev) == 2
    assert direction(0.5, Params(threshold=0.3)) == 1
    assert direction(0.5, Params(threshold=0.3, mode="reversal")) == -1
    assert direction(0.1, Params(threshold=0.3)) == 0

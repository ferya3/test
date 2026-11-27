import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assistant import backtest, run_analysis  # noqa: E402
from demo import demo_bounce_frames, demo_frames  # noqa: E402
from strategy import Params, alignment, analyze, is_bull_pin, main_trend, pivot_lows  # noqa: E402
import numpy as np  # noqa: E402


def mirror(frames):
    """قیمت‌ها را قرینه می‌کند (روند صعودی ↔ نزولی) تا منطق دوطرفه آزمایش شود."""
    out = {}
    for tf, df in frames.items():
        m = df.copy()
        base = 160_000
        m["open"], m["close"] = base - df["open"], base - df["close"]
        m["high"], m["low"] = base - df["low"], base - df["high"]
        out[tf] = m
    return out


def up_setup(frames, tf="1h"):
    return next(s for s in analyze(frames[tf], frames[tf], Params(), tf, tf) if s.kind == "up")


def test_pivots():
    low = np.array([5, 4, 3, 4, 5, 6, 2, 6, 7], dtype=float)
    assert list(pivot_lows(low, 2)) == [2, 6]


def test_pin_bar():
    p = Params()
    assert is_bull_pin(100, 101, 95, 100.8, p)
    assert not is_bull_pin(100, 105, 99, 104, p)


def test_reversal_short_in_daily_downtrend():
    f = demo_frames()
    st = up_setup(f)
    assert len(st.touches) >= 3
    assert st.break_time is not None
    assert st.stage == "reversal_signal"
    sig = st.signals[0]
    assert sig.side == "short" and sig.kind == "reversal"
    assert st.box["low"] <= sig.entry <= st.box["high"]
    assert sig.sl > st.box["high"]          # حد ضرر کمی بالاتر از باکس
    assert sig.tp < sig.entry and sig.rr >= 1
    assert sig.outcome == "win"
    assert main_trend(f["1d"], f["4h"])["main"] == "down"
    assert alignment(sig.side, "down") == "aligned"


def test_no_lookahead_before_pullback():
    f = demo_frames()
    st = up_setup(f)
    sig_time = st.signals[0].time
    cut = {tf: df[df["time"] < sig_time - pd.Timedelta(hours=2)].reset_index(drop=True) for tf, df in f.items()}
    st2 = up_setup(cut)
    assert st2.stage == "box_broken" and not st2.signals


def test_bounce_long_is_flagged_counter_trend():
    f = demo_bounce_frames()
    res = run_analysis("DEMO-B", f, "test", Params(), ["1h"], {"1h": "1h"}, fresh_bars=10_000)
    sig = res["signals"][0]
    assert sig.side == "long" and sig.kind == "bounce"
    assert sig.rr == 2.0 and sig.tp == pytest.approx(sig.entry + 2 * (sig.entry - sig.sl))
    st = res["setups"][0]
    assert sig.sl < st.box["low"]           # حد ضرر زیر باکس
    assert sig.alignment == "counter"       # روند روزانه نزولی است → هشدار


def test_mirror_gives_opposite_signals():
    f = mirror(demo_frames())
    st = next(s for s in analyze(f["1h"], f["1h"], Params(), "1h", "1h") if s.kind == "down")
    sig = st.signals[0]
    assert sig.side == "long" and sig.kind == "reversal"
    assert sig.sl < st.box["low"] and sig.tp > sig.entry
    assert main_trend(f["1d"], f["4h"])["main"] == "up"


def test_backtest_matches_live():
    f = demo_frames()
    sigs = backtest(f, Params(), "1h", "1h", 600)
    assert len(sigs) == 1 and sigs[0].outcome == "win" and sigs[0].alignment == "aligned"

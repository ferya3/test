"""داده‌ی ساختگی برای دیدن عملکرد دستیار بدون اینترنت.

سناریو: روند روزانه نزولی، یک اصلاح صعودی با ترند لاین ۴ برخوردی،
شکست خط، شکست باکس، پولبک به باکس و ریزش تا کف‌های قبلی.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# (ساعت، قیمت)
WAYPOINTS = [
    (0, 98000), (120, 91000), (200, 95000), (340, 86000), (420, 90500),
    (580, 80000), (660, 84500), (840, 72000),            # روند نزولی روزانه
    (860, 75000), (880, 74000), (900, 77200), (920, 76000),
    (940, 79400), (960, 78000), (990, 81500),            # اصلاح صعودی روی ترند لاین
    (1015, 76800), (1035, 78000), (1110, 73500), (1140, 74800),  # شکست، پولبک، ریزش
]


def path_to_ohlc(waypoints, start: str, minutes: int = 15, seed: int = 7,
                 jitter: float = 0.0001, wick: float = 0.00015) -> pd.DataFrame:
    per_hour = 60 // minutes
    x = np.array([h * per_hour for h, _ in waypoints])
    y = np.array([p for _, p in waypoints], dtype=float)
    n = int(x[-1]) + 1
    rng = np.random.default_rng(seed)
    close = np.interp(np.arange(n), x, y) * (1 + rng.normal(0, jitter, n))
    close[x] = y
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, wick, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, wick, n)))
    time = pd.date_range(start, periods=n, freq=f"{minutes}min", tz="UTC")
    return pd.DataFrame({"time": time, "open": open_, "high": high, "low": low,
                         "close": close, "volume": 1.0})


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    out = df.resample(rule, on="time").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    return out.dropna().reset_index()


# سناریوی دوم: همان اصلاح صعودی، ولی قیمت ترند لاین را می‌شکند، باکس را از بالا لمس می‌کند،
# پین‌بار صعودی می‌زند و FVG نزولی را می‌شکند → لانگ، ولی خلاف روند نزولی روزانه (هشدار).
WAYPOINTS_BOUNCE = WAYPOINTS[:15] + [(1010, 78250), (1011, 78290), (1040, 80800), (1070, 80300)]
PIN_BAR = {"open": 78250, "high": 78320, "low": 78000, "close": 78290}


def demo_frames(start: str = "2026-10-10") -> dict:
    m15 = path_to_ohlc(WAYPOINTS, start)
    return {"15m": m15, "1h": resample(m15, "1h"), "4h": resample(m15, "4h"), "1d": resample(m15, "1D")}


def demo_bounce_frames(start: str = "2026-10-10") -> dict:
    h1 = path_to_ohlc(WAYPOINTS_BOUNCE, start, minutes=60, seed=11)
    for k, v in PIN_BAR.items():
        h1.loc[1011, k] = v
    h1.loc[1012, "open"] = PIN_BAR["close"]
    return {"1h": h1, "4h": resample(h1, "4h"), "1d": resample(h1, "1D")}

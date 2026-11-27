"""دریافت کندل‌ها: بایننس (چند آدرس)، کوکوین به عنوان جایگزین، یا فایل CSV."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from strategy import TF_MS

BINANCE_HOSTS = ["https://api.binance.com", "https://data-api.binance.vision", "https://api1.binance.com"]
KUCOIN_HOST = "https://api.kucoin.com"
KUCOIN_TF = {"15m": "15min", "1h": "1hour", "4h": "4hour", "1d": "1day"}
QUOTES = ("USDT", "USDC", "FDUSD", "BTC", "ETH")

COLUMNS = ["time", "open", "high", "low", "close", "volume"]


class DataError(RuntimeError):
    pass


def _frame(rows: list, unit: str = "ms") -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["time"] = pd.to_datetime(df["time"].astype("int64"), unit=unit, utc=True)
    for c in COLUMNS[1:]:
        df[c] = df[c].astype(float)
    return df.drop_duplicates("time").sort_values("time").reset_index(drop=True)


def _drop_open_candle(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """کندلی که هنوز بسته نشده حذف می‌شود تا سیگنال روی کندل نیمه‌کاره صادر نشود."""
    now = pd.Timestamp.now(tz="UTC")
    closed = df["time"] + pd.Timedelta(milliseconds=TF_MS[tf]) <= now
    return df[closed].reset_index(drop=True)


def fetch_binance(symbol: str, tf: str, limit: int, session: requests.Session) -> pd.DataFrame:
    last_err = None
    for host in BINANCE_HOSTS:
        try:
            rows, end = [], None
            while len(rows) < limit:
                params = {"symbol": symbol, "interval": tf, "limit": min(1000, limit - len(rows))}
                if end is not None:
                    params["endTime"] = end
                r = session.get(f"{host}/api/v3/klines", params=params, timeout=15)
                r.raise_for_status()
                batch = r.json()
                if not batch:
                    break
                rows = [b[:6] for b in batch] + rows
                end = batch[0][0] - 1
                if len(batch) < params["limit"]:
                    break
            return _frame(rows)
        except Exception as e:  # آدرس بعدی را امتحان کن
            last_err = e
    raise DataError(f"بایننس در دسترس نیست ({last_err})")


def _kucoin_symbol(symbol: str) -> str:
    if "-" in symbol:
        return symbol
    for q in QUOTES:
        if symbol.endswith(q):
            return f"{symbol[:-len(q)]}-{q}"
    raise DataError(f"نماد {symbol} برای کوکوین قابل تبدیل نیست")


def fetch_kucoin(symbol: str, tf: str, limit: int, session: requests.Session) -> pd.DataFrame:
    sym, step = _kucoin_symbol(symbol), TF_MS[tf] // 1000
    end = int(time.time())
    rows = []
    while len(rows) < limit:
        start = end - step * 1500
        r = session.get(f"{KUCOIN_HOST}/api/v1/market/candles",
                        params={"type": KUCOIN_TF[tf], "symbol": sym, "startAt": start, "endAt": end}, timeout=15)
        r.raise_for_status()
        data = r.json().get("data") or []
        if not data:
            break
        # [time, open, close, high, low, volume, turnover]
        rows = [[int(d[0]), d[1], d[3], d[4], d[2], d[5]] for d in data] + rows
        end = int(data[-1][0]) - 1
    if not rows:
        raise DataError(f"کوکوین برای {sym} داده‌ای نداد")
    return _frame(rows[-limit:] if len(rows) > limit else rows, unit="s").tail(limit).reset_index(drop=True)


def load_csv(csv_dir: str, symbol: str, tf: str) -> pd.DataFrame:
    """فایل‌هایی با نام SYMBOL_TF.csv و ستون‌های time,open,high,low,close[,volume]."""
    path = Path(csv_dir) / f"{symbol}_{tf}.csv"
    if not path.exists():
        raise DataError(f"فایل {path} پیدا نشد")
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    if "volume" not in df:
        df["volume"] = 0.0
    t = df["time"]
    if np.issubdtype(t.dtype, np.number):
        unit = "ms" if t.iloc[0] > 1e11 else "s"
        df["time"] = pd.to_datetime(t, unit=unit, utc=True)
    else:
        df["time"] = pd.to_datetime(t, utc=True)
    return df[COLUMNS].sort_values("time").reset_index(drop=True)


LIMITS = {"1d": 400, "4h": 700, "1h": 1500, "15m": 1500}


def load_symbol(symbol: str, tfs: list[str], source: str = "auto", csv_dir: str | None = None,
                drop_open: bool = True) -> tuple[dict, str]:
    """همه‌ی تایم‌فریم‌های لازم را برمی‌گرداند: ({tf: df}, نام منبع)."""
    symbol = symbol.upper()
    if source == "csv":
        return {tf: load_csv(csv_dir, symbol, tf) for tf in tfs}, "CSV"
    session = requests.Session()
    order = {"auto": [("Binance", fetch_binance), ("KuCoin", fetch_kucoin)],
             "binance": [("Binance", fetch_binance)], "kucoin": [("KuCoin", fetch_kucoin)]}[source]
    errors = []
    for name, fn in order:
        try:
            frames = {tf: fn(symbol, tf, LIMITS[tf], session) for tf in tfs}
            if drop_open:
                frames = {tf: _drop_open_candle(df, tf) for tf, df in frames.items()}
            return frames, name
        except Exception as e:
            errors.append(f"{name}: {e}")
    raise DataError(" | ".join(errors))

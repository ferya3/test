"""منطق استراتژی: ترند لاین، باکس، تغییر روند، پولبک، FVG و پین‌بار.

همه‌ی محاسبات روی «حالت نرمال» انجام می‌شود: ترند لاین صعودی روی کف‌ها.
برای ترند لاین نزولی (روی سقف‌ها) قیمت‌ها قرینه می‌شوند (×-1)، همان منطق اجرا
می‌شود و نتیجه دوباره به قیمت واقعی برگردانده می‌شود.

قانون مهم: هر تحلیل فقط از کندل‌های بسته‌شده تا همان لحظه استفاده می‌کند،
پس بک‌تست به آینده نگاه نمی‌کند.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

TF_MS = {"15m": 15 * 60_000, "1h": 60 * 60_000, "4h": 240 * 60_000, "1d": 1440 * 60_000}


# ---------------------------------------------------------------- تنظیمات
@dataclass
class Params:
    lookback: int = 320          # چند کندل آخر برای پیدا کردن ترند لاین
    anchor_k: int = 4            # کف/سقف «اصلی» برای لنگر خط: k کندل در هر طرف
    touch_k: int = 2             # کف/سقف کوچک‌تر که به عنوان برخورد شمرده می‌شود
    min_touches: int = 3         # شرط اعتبار ترند لاین
    min_touch_gap: int = 4       # فاصله‌ی حداقل بین دو برخورد (کندل)
    touch_tol_atr: float = 0.35  # تلورانس برخورد = این ضریب × ATR
    min_span: int = 20           # فاصله‌ی اولین تا آخرین برخورد (کندل)
    break_buffer_atr: float = 0.1  # بسته شدن زیر خط به این اندازه = شکست
    box_k: int = 2               # برای پیدا کردن سقف قبلی هنگام تعیین باکس
    sl_buffer_atr: float = 0.15  # حد ضرر «کمی» بالاتر/پایین‌تر از باکس
    setup_expiry: int = 40       # حداکثر انتظار برای پولبک بعد از شکست باکس (کندلِ تایم فریم ترند لاین)
    min_target_rr: float = 1.0   # کف قبلی فقط وقتی هدف است که حداقل این R:R را بدهد
    fallback_rr: float = 2.0     # اگر کف قبلی مناسب نبود، هدف = این R:R
    bounce_window: int = 12      # بعد از رسیدن به باکس، چند کندل منتظر پین‌بار+FVG
    bounce_rr: float = 2.0       # معامله‌ی برگشت از باکس: حد سود با R:R نهایتاً 2
    pin_wick_body: float = 2.0   # سایه‌ی پین‌بار حداقل ۲ برابر بدنه
    pin_wick_range: float = 0.55  # و حداقل ۵۵٪ کل کندل
    require_fvg: bool = True     # برای ورود برگشتی، شکست FVG الزامی است
    trend_k: int = 3             # کف/سقف برای تشخیص روند روزانه/۴ساعته

    def update(self, overrides: dict) -> "Params":
        for key, value in overrides.items():
            if not hasattr(self, key):
                raise KeyError(f"تنظیم ناشناخته: {key}")
            current = getattr(self, key)
            if isinstance(current, bool):
                value = str(value).lower() in ("1", "true", "yes", "on")
            setattr(self, key, type(current)(value))
        return self


# ---------------------------------------------------------------- خروجی‌ها
@dataclass
class Signal:
    side: str                  # 'long' یا 'short'
    kind: str                  # 'reversal' = شکست باکس + پولبک | 'bounce' = برگشت از باکس
    time: pd.Timestamp         # کندل ورود
    known_at: pd.Timestamp     # زمانی که سیگنال قابل اجرا شد
    entry: float
    sl: float
    tp: float
    rr: float
    targets: list = field(default_factory=list)
    line_tf: str = ""
    box_tf: str = ""
    alignment: str = ""        # 'aligned' / 'counter' / 'neutral'
    outcome: str = "open"      # 'open' / 'win' / 'loss'
    outcome_time: Optional[pd.Timestamp] = None

    @property
    def key(self) -> tuple:
        return (self.line_tf, self.side, self.kind, str(self.time))


@dataclass
class Setup:
    line_tf: str
    box_tf: str
    kind: str                  # 'up' = ترند لاین صعودی (کف‌ها) / 'down' = نزولی (سقف‌ها)
    line_start: tuple          # (time, price)
    line_end: tuple            # (time, price) تا کندل شکست یا آخرین کندل
    touches: list              # [(time, price), ...]
    break_time: Optional[pd.Timestamp] = None
    box: Optional[dict] = None  # {'time','low','high','top_time'}
    stage: str = "line_active"
    stage_time: Optional[pd.Timestamp] = None
    events: list = field(default_factory=list)  # [(time, code)]
    signals: list = field(default_factory=list)


# ---------------------------------------------------------------- ابزارهای پایه
def to_ms(series: pd.Series) -> np.ndarray:
    return series.dt.as_unit("ms").astype("int64").to_numpy()


def ts(ms: int) -> pd.Timestamp:
    return pd.Timestamp(int(ms), unit="ms", tz="UTC")


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 14) -> np.ndarray:
    prev = np.r_[close[0], close[:-1]]
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev), np.abs(low - prev)))
    return pd.Series(tr).rolling(n, min_periods=1).mean().to_numpy()


def pivot_lows(low: np.ndarray, k: int) -> np.ndarray:
    """کف‌هایی که k کندل چپ و راستشان بالاتر است (فقط کف‌های تأییدشده)."""
    if len(low) < 2 * k + 1:
        return np.array([], dtype=int)
    win = sliding_window_view(low, 2 * k + 1)
    return np.flatnonzero(win.argmin(axis=1) == k) + k


def pivot_highs(high: np.ndarray, k: int) -> np.ndarray:
    return pivot_lows(-high, k)


def is_bull_pin(o: float, h: float, l: float, c: float, p: Params) -> bool:
    rng = h - l
    if rng <= 0:
        return False
    body = abs(c - o)
    lower = min(o, c) - l
    upper = h - max(o, c)
    return lower >= p.pin_wick_body * body and lower >= p.pin_wick_range * rng and upper <= 0.3 * rng


def _thin(idx: np.ndarray, gap: int) -> np.ndarray:
    """برخوردهای خیلی نزدیک به هم یکی حساب می‌شوند."""
    out = []
    for i in idx:
        if not out or i - out[-1] >= gap:
            out.append(int(i))
    return np.array(out, dtype=int)


class _Frame:
    """آرایه‌های numpy یک دیتافریم، در حالت نرمال (s=1) یا قرینه (s=-1)."""

    def __init__(self, df: pd.DataFrame, s: int):
        self.t = to_ms(df["time"])
        o, h, l, c = (df[x].to_numpy(float) for x in ("open", "high", "low", "close"))
        if s == 1:
            self.o, self.h, self.l, self.c = o, h, l, c
        else:
            self.o, self.h, self.l, self.c = -o, -l, -h, -c
        self.n = len(df)
        self.atr = atr(self.h, self.l, self.c)


# ---------------------------------------------------------------- ترند لاین
@dataclass
class _Line:
    i0: int
    p0: float
    slope: float
    touches: np.ndarray
    break_idx: Optional[int]
    tol: float

    def at(self, i):
        return self.p0 + self.slope * (np.asarray(i) - self.i0)


def find_trendline(f: _Frame, p: Params) -> Optional[_Line]:
    """جدیدترین ترند لاین صعودی معتبر (حداقل ۳ برخورد، بدون بسته شدن زیر خط)."""
    n = f.n
    if n < p.min_span + 2 * p.anchor_k + 2:
        return None
    start = max(0, n - p.lookback)
    unit = float(np.median(f.atr[start:]))
    tol = p.touch_tol_atr * unit
    anchors = pivot_lows(f.l, p.anchor_k)
    anchors = anchors[anchors >= start]
    small = pivot_lows(f.l, p.touch_k)
    small = small[small >= start]
    best, best_key = None, None
    for ai, i in enumerate(anchors):
        cand = small[small >= i]
        for j in anchors[ai + 1:]:
            if j - i < p.min_touch_gap or f.l[j] <= f.l[i]:
                continue
            slope = (f.l[j] - f.l[i]) / (j - i)
            d = f.l[cand] - (f.l[i] + slope * (cand - i))
            viol = np.flatnonzero(d < -tol)            # کفی که خط را قطع کرده
            lim = viol[0] if viol.size else cand.size
            touches = _thin(cand[:lim][np.abs(d[:lim]) <= tol], p.min_touch_gap)
            if touches.size < p.min_touches:
                continue
            last = int(touches[-1])
            if last - i < p.min_span:
                continue
            seg = np.arange(i, last + 1)
            if np.any(f.c[seg] < f.l[i] + slope * (seg - i) - tol):
                continue
            key = (last, touches.size, -int(i))
            if best_key is None or key > best_key:
                best_key = key
                best = _Line(int(i), float(f.l[i]), float(slope), touches, None, tol)
    if best is None:
        return None
    rest = np.arange(int(best.touches[-1]) + 1, n)
    if rest.size:
        buf = p.break_buffer_atr * unit
        br = np.flatnonzero(f.c[rest] < best.at(rest) - buf)
        if br.size:
            best.break_idx = int(rest[br[0]])
    return best


# ---------------------------------------------------------------- باکس
def find_box(b: _Frame, s_idx: int, e_idx: int, p: Params) -> Optional[dict]:
    """کندلی که باعث آخرین صعود شد: پایین‌ترین کندل بین سقف قبلی و سقف آخر."""
    if e_idx - s_idx < 2:
        return None
    top = s_idx + int(np.argmax(b.h[s_idx:e_idx + 1]))
    ph = pivot_highs(b.h, p.box_k)
    ph = ph[(ph >= s_idx) & (ph < top) & (b.h[ph] < b.h[top])]
    a = int(ph[-1]) + 1 if ph.size else s_idx
    if top - a < 1:
        a = s_idx
    if top <= a:
        return None
    origin = a + int(np.argmin(b.l[a:top]))
    return {"origin": origin, "top": top, "lo": float(b.l[origin]), "hi": float(b.h[origin])}


def _first(mask: np.ndarray) -> Optional[int]:
    idx = np.flatnonzero(mask)
    return int(idx[0]) if idx.size else None


# ---------------------------------------------------------------- تحلیل یک جهت
def _analyze(ldf: pd.DataFrame, bdf: pd.DataFrame, p: Params, line_tf: str, box_tf: str, s: int) -> Optional[Setup]:
    L, B = _Frame(ldf, s), _Frame(bdf, s)
    line = find_trendline(L, p)
    if line is None:
        return None
    real = lambda x: float(s * x)  # noqa: E731
    ldur, bdur = TF_MS[line_tf], TF_MS[box_tf]
    end_i = line.break_idx if line.break_idx is not None else L.n - 1
    touches = [(ts(L.t[i]), real(L.l[i])) for i in line.touches]
    setup = Setup(
        line_tf=line_tf, box_tf=box_tf, kind="up" if s == 1 else "down",
        line_start=(ts(L.t[line.i0]), real(line.p0)),
        line_end=(ts(L.t[end_i]), real(line.at(end_i))),
        touches=touches,
    )
    events = [(ts(L.t[line.touches[-1]] + ldur), "line_active")]
    if line.break_idx is not None:
        setup.break_time = ts(L.t[line.break_idx])
        events.append((ts(L.t[line.break_idx] + ldur), "line_broken"))

    # ---- باکس روی تایم فریم کوچک‌تر
    end_close = L.t[end_i] + ldur
    b_s = int(np.searchsorted(B.t, L.t[line.i0]))
    b_e = int(np.searchsorted(B.t, end_close - bdur, side="right")) - 1
    box = find_box(B, b_s, b_e, p) if b_e > b_s else None
    if box is None:
        setup.events = sorted(events, key=lambda e: e[0])
        setup.stage_time, setup.stage = setup.events[-1]
        return setup
    lo, hi, top = box["lo"], box["hi"], box["top"]
    bunit = float(np.median(B.atr[max(0, B.n - p.lookback):]))
    sl_buf = p.sl_buffer_atr * bunit
    setup.box = {
        "time": ts(B.t[box["origin"]]), "top_time": ts(B.t[top]),
        "low": min(real(lo), real(hi)), "high": max(real(lo), real(hi)),
    }
    signals = []

    # ---- سناریوی ۱: شکست ترند لاین → شکست باکس → پولبک → ورود خلاف روند قبلی
    if line.break_idx is not None:
        c0 = max(int(np.searchsorted(B.t, L.t[line.break_idx])), top + 1)
        k = _first(B.c[c0:] < lo)
        if k is not None:
            confirm = c0 + k
            known = max(L.t[line.break_idx] + ldur, B.t[confirm] + bdur)
            events.append((ts(known), "box_broken"))
            p0 = int(np.searchsorted(B.t, known))
            k = _first(B.h[p0:] >= lo)
            pb = p0 + k if k is not None else None
            deadline = known + p.setup_expiry * ldur
            if pb is not None and B.t[pb] <= deadline:
                entry = min(max(lo, B.o[pb]), hi)
                sl = hi + sl_buf
                risk = sl - entry
                lows = L.l[pivot_lows(L.l, p.touch_k)]
                lows_t = L.t[pivot_lows(L.l, p.touch_k)]
                prior = sorted({float(x) for x, t in zip(lows, lows_t) if t < B.t[pb] and x < entry}, reverse=True)
                good = [x for x in prior if (entry - x) / risk >= p.min_target_rr]
                tp = good[0] if good else entry - p.fallback_rr * risk
                signals.append(Signal(
                    side="short" if s == 1 else "long", kind="reversal",
                    time=ts(B.t[pb]), known_at=ts(B.t[pb]),
                    entry=real(entry), sl=real(sl), tp=real(tp), rr=round((entry - tp) / risk, 2),
                    targets=[real(x) for x in good[:3]], line_tf=line_tf, box_tf=box_tf,
                ))
                events.append((ts(B.t[pb]), "reversal_signal"))
            elif pb is not None or B.t[-1] + bdur > deadline:
                events.append((ts(deadline), "expired"))

    # ---- سناریوی ۲: پولبک به باکس از بالا + پین‌بار + شکست FVG → ورود هم‌جهت روند قبلی
    k = _first(B.l[top + 1:] <= hi)
    if k is not None:
        touch = top + 1 + k
        if B.c[touch] >= lo:
            events.append((ts(B.t[touch] + bdur), "bounce_touch"))
            last = min(B.n - 1, touch + p.bounce_window)
            pin, sig, failed = None, None, False
            for b in range(touch, last + 1):
                if B.c[b] < lo:
                    failed = True
                    break
                if pin is None and B.l[b] <= hi + line.tol and is_bull_pin(B.o[b], B.h[b], B.l[b], B.c[b], p):
                    pin = b
                if pin is not None:
                    gaps = [B.l[g - 2] for g in range(top + 2, b + 1) if B.h[g] < B.l[g - 2]]
                    if not p.require_fvg or (gaps and B.c[b] > gaps[-1]):
                        sig = b
                        break
            if sig is not None:
                entry, sl = B.c[sig], lo - sl_buf
                risk = entry - sl
                tp = entry + p.bounce_rr * risk
                signals.append(Signal(
                    side="long" if s == 1 else "short", kind="bounce",
                    time=ts(B.t[sig]), known_at=ts(B.t[sig] + bdur),
                    entry=real(entry), sl=real(sl), tp=real(tp), rr=p.bounce_rr,
                    targets=[real(tp)], line_tf=line_tf, box_tf=box_tf,
                ))
                events.append((ts(B.t[sig] + bdur), "bounce_signal"))
            elif failed:
                if line.break_idx is None:  # باکس بدون شکست ترند لاین از دست رفت: طبق استراتژی سیگنالی نیست
                    events.append((ts(B.t[b] + bdur), "box_lost"))
            elif last - touch >= p.bounce_window:
                events.append((ts(B.t[b] + bdur), "bounce_failed"))
            elif pin is not None:
                events.append((ts(B.t[pin] + bdur), "bounce_pin"))

    setup.events = sorted(events, key=lambda e: e[0])
    setup.stage_time, setup.stage = setup.events[-1]
    for sig in signals:
        simulate(sig, bdf)
    setup.signals = signals
    return setup


def simulate(sig: Signal, bdf: pd.DataFrame) -> Signal:
    """نتیجه‌ی معامله: کدام زودتر خورده، حد سود یا حد ضرر؟ (کندل مشترک = ضرر)"""
    t = to_ms(bdf["time"])
    h, l = bdf["high"].to_numpy(float), bdf["low"].to_numpy(float)
    start = int(np.searchsorted(t, sig.time.value // 1_000_000))
    if sig.kind == "bounce":
        start += 1
    for b in range(start, len(t)):
        if sig.side == "short":
            hit_sl, hit_tp = h[b] >= sig.sl, l[b] <= sig.tp
        else:
            hit_sl, hit_tp = l[b] <= sig.sl, h[b] >= sig.tp
        if b == start and sig.kind == "reversal":
            hit_tp = False  # در کندل پر شدن سفارش، ترتیب درون کندل معلوم نیست
        if hit_sl:
            sig.outcome, sig.outcome_time = "loss", ts(t[b])
            return sig
        if hit_tp:
            sig.outcome, sig.outcome_time = "win", ts(t[b])
            return sig
    sig.outcome, sig.outcome_time = "open", None
    return sig


def analyze(ldf: pd.DataFrame, bdf: pd.DataFrame, p: Params, line_tf: str, box_tf: str) -> list[Setup]:
    """هر دو جهت: ترند لاین صعودی (کف‌ها) و نزولی (سقف‌ها)."""
    out = []
    for s in (1, -1):
        st = _analyze(ldf, bdf, p, line_tf, box_tf, s)
        if st is not None:
            out.append(st)
    return out


# ---------------------------------------------------------------- روند کلی
def market_trend(df: Optional[pd.DataFrame], k: int = 3) -> str:
    """'up' سقف و کف بالاتر | 'down' سقف و کف پایین‌تر | 'range' | 'unknown'"""
    if df is None or len(df) < 6 * k:
        return "unknown"
    h, l, c = (df[x].to_numpy(float) for x in ("high", "low", "close"))
    ph, pl = pivot_highs(h, k), pivot_lows(l, k)
    if ph.size < 2 or pl.size < 2:
        return "unknown"
    hh, hl = h[ph[-1]] > h[ph[-2]], l[pl[-1]] > l[pl[-2]]
    if hh and hl:
        return "range" if c[-1] < l[pl[-1]] else "up"
    if not hh and not hl:
        return "range" if c[-1] > h[ph[-1]] else "down"
    return "range"


def main_trend(d1: Optional[pd.DataFrame], h4: Optional[pd.DataFrame], k: int = 3) -> dict:
    t1, t4 = market_trend(d1, k), market_trend(h4, k)
    main = t1 if t1 in ("up", "down") else t4
    return {"1d": t1, "4h": t4, "main": main, "source": "1d" if t1 in ("up", "down") else "4h"}


def alignment(side: str, trend: str) -> str:
    if trend not in ("up", "down"):
        return "neutral"
    return "aligned" if (side == "long") == (trend == "up") else "counter"

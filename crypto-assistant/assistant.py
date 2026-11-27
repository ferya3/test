#!/usr/bin/env python3
"""دستیار استراتژی ترند لاین + باکس برای ارزهای دیجیتال.

نمونه‌ها:
  python assistant.py demo                         # بدون اینترنت، روی داده‌ی ساختگی
  python assistant.py scan BTCUSDT ETHUSDT         # بررسی لحظه‌ای + گزارش HTML
  python assistant.py watch BTCUSDT SOLUSDT --every 15 --telegram
  python assistant.py backtest BTCUSDT --tf 1h --bars 1500
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import report
from data import DataError, LIMITS, load_symbol
from strategy import TF_MS, Params, alignment, analyze, main_trend, simulate, to_ms

DEFAULT_LINE_TFS = ["4h", "1h", "15m"]
DEFAULT_BOX = {"4h": "1h", "1h": "1h", "15m": "15m"}
HERE = Path(__file__).resolve().parent

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def _cut(df: pd.DataFrame | None, tf: str, at_ms: int) -> pd.DataFrame | None:
    """فقط کندل‌هایی که تا لحظه‌ی at_ms بسته شده‌اند."""
    if df is None:
        return None
    return df[to_ms(df["time"]) + TF_MS[tf] <= at_ms]


def run_analysis(symbol: str, frames: dict, source: str, p: Params, line_tfs: list[str], box_map: dict,
                 fresh_bars: int = 3) -> dict:
    trend = main_trend(frames.get("1d"), frames.get("4h"), p.trend_k)
    setups, signals, fresh, seen = [], [], [], set()
    for tf in line_tfs:
        btf = box_map.get(tf, tf)
        if tf not in frames or btf not in frames:
            continue
        for st in analyze(frames[tf], frames[btf], p, tf, btf):
            setups.append(st)
            for s in st.signals:
                dup = (s.side, s.kind, s.box_tf, s.time)
                if dup in seen:  # همان ورود از ترند لاین تایم‌فریم بالاتر قبلاً ثبت شده
                    continue
                seen.add(dup)
                at = s.known_at.value // 1_000_000
                tr = main_trend(_cut(frames.get("1d"), "1d", at), _cut(frames.get("4h"), "4h", at), p.trend_k)
                s.alignment = alignment(s.side, tr["main"])
                signals.append(s)
                last_close = frames[btf]["time"].iloc[-1] + pd.Timedelta(milliseconds=TF_MS[btf])
                if s.known_at >= last_close - pd.Timedelta(milliseconds=TF_MS[btf] * fresh_bars):
                    fresh.append(s)
    last_time = max(df["time"].iloc[-1] for df in frames.values())
    signals.sort(key=lambda s: s.known_at, reverse=True)
    return {"symbol": symbol, "source": source, "trend": trend, "setups": setups, "signals": signals,
            "fresh": fresh, "frames": frames, "last_time": last_time}


# ---------------------------------------------------------------- اعلان
def notify_telegram(text: str) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("(تلگرام: متغیرهای TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID تنظیم نشده‌اند)")
        return
    import requests
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat, "text": text}, timeout=15).raise_for_status()
    except Exception as e:
        print(f"(ارسال تلگرام ناموفق بود: {e})")


def bell() -> None:
    print("\a", end="", flush=True)


# ---------------------------------------------------------------- دستورات
def write_html(results: list[dict], path: Path, meta: dict, tz: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.html_report(results, meta, tz), encoding="utf-8")
    print(f"\nگزارش نموداری: {path}")


def now_text(tz: str) -> str:
    return datetime.now(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")


def cmd_scan(args, p: Params, once: bool = True) -> list[dict]:
    tfs = sorted(set(args.tf) | {args.box_map.get(t, t) for t in args.tf} | {"1d", "4h"}, key=lambda t: TF_MS[t])
    results = []
    for sym in args.symbols:
        try:
            frames, source = load_symbol(sym, tfs, args.source, args.csv_dir)
        except DataError as e:
            print(f"✗ {sym}: داده دریافت نشد → {e}")
            continue
        res = run_analysis(sym.upper(), frames, source, p, args.tf, args.box_map)
        results.append(res)
        print(report.console_report(res, args.tz))
    if results and not args.no_html:
        write_html(results, Path(args.html), {"source": ", ".join(sorted({r["source"] for r in results})),
                                              "generated": now_text(args.tz)}, args.tz)
    return results


def cmd_watch(args, p: Params) -> None:
    state_file = HERE / ".seen.json"
    try:
        seen = set(json.loads(state_file.read_text()))
    except Exception:
        seen = set()
    print(f"دستیار در حال پایش {', '.join(args.symbols)} هر {args.every} دقیقه. برای توقف Ctrl+C.")
    while True:
        results = cmd_scan(args, p)
        for res in results:
            for st in res["setups"]:
                key = f"{res['symbol']}|{st.line_tf}|{st.kind}|{st.stage}|{st.stage_time}"
                if key in seen:
                    continue
                seen.add(key)
                fresh_stage = st.stage_time >= res["last_time"] - pd.Timedelta(milliseconds=TF_MS[st.box_tf] * 3)
                if st.stage in ("box_broken", "bounce_touch", "bounce_pin") and fresh_stage:
                    msg = f"👀 {res['symbol']} [{st.line_tf}] {report.stage_text(st)}"
                    print(msg)
                    if args.telegram:
                        notify_telegram(msg)
            for s in res["fresh"]:
                key = f"{res['symbol']}|{s.key}"
                if key in seen:
                    continue
                seen.add(key)
                text = report.signal_text(res["symbol"], s, res["trend"], args.tz)
                bell()
                print("\n" + text + "\n")
                if args.telegram:
                    notify_telegram(text)
        try:
            state_file.write_text(json.dumps(sorted(seen)[-2000:]))
        except OSError:
            pass
        time.sleep(args.every * 60)


def backtest(frames: dict, p: Params, line_tf: str, box_tf: str, bars: int) -> list:
    ldf, bdf = frames[line_tf], frames[box_tf]
    lms, bms = to_ms(ldf["time"]), to_ms(bdf["time"])
    ldur, bdur = TF_MS[line_tf], TF_MS[box_tf]
    win_l = p.lookback + 20
    win_b = int(win_l * ldur / bdur) + 50
    found = {}
    for t in range(max(p.lookback // 2, len(ldf) - bars), len(ldf)):
        cut = lms[t] + ldur
        bend = int(np.searchsorted(bms, cut - bdur, side="right"))
        l = ldf.iloc[max(0, t + 1 - win_l): t + 1]
        b = bdf.iloc[max(0, bend - win_b): bend]
        if len(b) < 10:
            continue
        for st in analyze(l, b, p, line_tf, box_tf):
            for s in st.signals:
                found.setdefault(s.key, s)
    sigs = sorted(found.values(), key=lambda s: s.known_at)
    for s in sigs:
        simulate(s, bdf)
        at = s.known_at.value // 1_000_000
        tr = main_trend(_cut(frames.get("1d"), "1d", at), _cut(frames.get("4h"), "4h", at), p.trend_k)
        s.alignment = alignment(s.side, tr["main"])
    return sigs


def cmd_backtest(args, p: Params) -> None:
    line_tf = args.tf[0]
    box_tf = args.box_map.get(line_tf, line_tf)
    ratio = TF_MS[line_tf] // TF_MS[box_tf]
    need = args.bars + p.lookback + 50
    for tf, n in ((line_tf, need), (box_tf, need * ratio + 50), ("1d", 400), ("4h", max(700, need if line_tf == "4h" else 0))):
        LIMITS[tf] = max(LIMITS.get(tf, 0), n)
    tfs = sorted({line_tf, box_tf, "1d", "4h"}, key=lambda t: TF_MS[t])
    for sym in args.symbols:
        try:
            frames, source = load_symbol(sym, tfs, args.source, args.csv_dir)
        except DataError as e:
            print(f"✗ {sym}: داده دریافت نشد → {e}")
            continue
        print(f"بک‌تست {sym} روی {len(frames[line_tf])} کندل {line_tf} از {source} ...")
        sigs = backtest(frames, p, line_tf, box_tf, args.bars)
        print(report.backtest_text(sym.upper(), line_tf, box_tf, sigs, args.tz))


def cmd_demo(args, p: Params) -> None:
    from demo import demo_bounce_frames, demo_frames
    results = []
    for sym, frames in (("DEMO-A", demo_frames()), ("DEMO-B", demo_bounce_frames())):
        res = run_analysis(sym, frames, "داده‌ی ساختگی", p, args.tf, args.box_map, fresh_bars=10_000)
        results.append(res)
        print(report.console_report(res, args.tz))
        print(report.backtest_text(sym, "1h", "1h", backtest(frames, p, "1h", "1h", 600), args.tz))
    if not args.no_html:
        write_html(results, Path(args.html), {
            "source": "داده‌ی ساختگی (دمو)", "generated": now_text(args.tz), "badge": "دمو",
            "note": "این نمودارها روی داده‌ی ساختگی ساخته شده‌اند تا رفتار دستیار را ببینید. "
                    "DEMO-A: شکست ترند لاین صعودی، شکست باکس، پولبک و شورت هم‌جهت با روند روزانه. "
                    "DEMO-B: شکست ترند لاین ولی باکس از بالا حمایت شد؛ پین‌بار و شکست FVG سیگنال لانگ داد "
                    "که خلاف روند نزولی روزانه است و دستیار هشدار داده است."}, args.tz)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="دستیار استراتژی ترند لاین و باکس")
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--tf", nargs="+", default=DEFAULT_LINE_TFS, choices=["4h", "1h", "15m"],
                        help="تایم‌فریم‌های رسم ترند لاین")
    common.add_argument("--box", nargs="*", default=[], metavar="TF=BOX",
                        help="تایم‌فریم باکس برای هر خط، مثلاً 1h=15m")
    common.add_argument("--source", default="auto", choices=["auto", "binance", "kucoin", "csv"])
    common.add_argument("--csv-dir", default="data", help="پوشه‌ی فایل‌های SYMBOL_TF.csv")
    common.add_argument("--tz", default="Asia/Tehran")
    common.add_argument("--html", default=str(HERE / "reports" / "report.html"))
    common.add_argument("--no-html", action="store_true")
    common.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE", help="تغییر تنظیمات استراتژی")
    for name in ("scan", "watch", "backtest"):
        sp = sub.add_parser(name, parents=[common])
        sp.add_argument("symbols", nargs="+")
        if name == "watch":
            sp.add_argument("--every", type=int, default=15, help="فاصله‌ی بررسی (دقیقه)")
            sp.add_argument("--telegram", action="store_true", help="ارسال هشدار به تلگرام")
        if name == "backtest":
            sp.add_argument("--bars", type=int, default=1000, help="تعداد کندل تایم‌فریم خط برای بک‌تست")
    sub.add_parser("demo", parents=[common])
    args = ap.parse_args(argv)

    p = Params()
    settings = HERE / "settings.json"
    if settings.exists():
        p.update(json.loads(settings.read_text(encoding="utf-8")))
    p.update(dict(kv.split("=", 1) for kv in args.set))
    args.box_map = dict(DEFAULT_BOX, **dict(kv.split("=", 1) for kv in args.box))

    {"scan": cmd_scan, "watch": cmd_watch, "backtest": cmd_backtest, "demo": cmd_demo}[args.cmd](args, p)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nمتوقف شد.")

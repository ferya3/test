"""گزارش فارسی: متن کنسول/تلگرام و صفحه‌ی HTML با نمودار."""
from __future__ import annotations

import html
import json
from zoneinfo import ZoneInfo

import pandas as pd

from strategy import TF_MS, Setup, Signal

TREND_FA = {"up": "صعودی", "down": "نزولی", "range": "خنثی (رنج)", "unknown": "نامشخص"}
SIDE_FA = {"long": "لانگ (خرید)", "short": "شورت (فروش)"}
KIND_FA = {"reversal": "تغییر روند: شکست باکس + پولبک", "bounce": "برگشت از باکس: پین‌بار + شکست FVG"}
OUTCOME_FA = {"open": "باز / در جریان", "win": "به حد سود رسید", "loss": "حد ضرر خورد"}
ALIGN_FA = {
    "aligned": "هم‌جهت با روند کلی بازار",
    "counter": "⚠️ خلاف روند کلی بازار — طبق استراتژی معامله فقط در جهت روند کلی است",
    "neutral": "روند کلی خنثی/نامشخص است — با احتیاط",
}


def _words(kind: str) -> dict:
    if kind == "up":
        return {"line": "ترند لاین صعودی (روی کف‌ها)", "down": "پایین", "from": "بالا",
                "rev": "شورت", "cont": "لانگ", "pin": "پین‌بار صعودی"}
    return {"line": "ترند لاین نزولی (روی سقف‌ها)", "down": "بالا", "from": "پایین",
            "rev": "لانگ", "cont": "شورت", "pin": "پین‌بار نزولی"}


def stage_text(st: Setup) -> str:
    w = _words(st.kind)
    n = len(st.touches)
    return {
        "line_active": f"{w['line']} با {n} برخورد معتبر است و هنوز شکسته نشده.",
        "line_broken": f"{w['line']} شکسته شد. منتظر شکست رو به {w['down']} باکس برای تأیید تغییر روند.",
        "box_broken": f"باکس رو به {w['down']} شکست و تغییر روند تأیید شد. منتظر پولبک به باکس برای ورود {w['rev']}.",
        "reversal_signal": f"پولبک به باکس انجام شد: سیگنال {w['rev']}.",
        "expired": "پولبک به باکس در زمان مقرر انجام نشد و ستاپ منقضی شد.",
        "bounce_touch": f"قیمت از {w['from']} به باکس برگشته. منتظر {w['pin']} و شکست FVG برای ورود {w['cont']}.",
        "bounce_pin": f"{w['pin']} روی باکس تشکیل شد. منتظر شکست FVG برای ورود {w['cont']}.",
        "bounce_signal": f"{w['pin']} و شکست FVG روی باکس: سیگنال {w['cont']}.",
        "bounce_failed": "برگشت از باکس در زمان مقرر تأیید نشد.",
        "box_lost": "باکس شکسته شد ولی ترند لاین هنوز سالم است؛ طبق استراتژی سیگنالی نیست.",
    }.get(st.stage, st.stage)


def fmt_price(x: float) -> str:
    a = abs(x)
    d = 2 if a >= 100 else 4 if a >= 1 else 6
    return f"{x:,.{d}f}"


def fmt_time(t: pd.Timestamp | None, tz: str) -> str:
    if t is None:
        return "-"
    return t.tz_convert(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- متن
def signal_text(symbol: str, s: Signal, trend: dict, tz: str) -> str:
    risk = abs(s.entry - s.sl)
    lines = [
        f"🔔 {symbol} | سیگنال {SIDE_FA[s.side]}",
        f"نوع: {KIND_FA[s.kind]}",
        f"ترند لاین: {s.line_tf} | باکس: {s.box_tf} | زمان: {fmt_time(s.known_at, tz)}",
        f"ورود: {fmt_price(s.entry)}",
        f"حد ضرر: {fmt_price(s.sl)}  (ریسک {risk / s.entry * 100:.2f}٪)",
        f"حد سود: {fmt_price(s.tp)}  (R:R {s.rr:.2f})",
    ]
    if len(s.targets) > 1:
        lines.append("کف/سقف‌های بعدی: " + " ، ".join(fmt_price(x) for x in s.targets[1:]))
    lines.append(f"روند کلی ({trend['source']}): {TREND_FA[trend['main']]} → {ALIGN_FA[s.alignment]}")
    lines.append(f"وضعیت: {OUTCOME_FA[s.outcome]}")
    return "\n".join(lines)


def console_report(res: dict, tz: str) -> str:
    tr = res["trend"]
    out = [
        "═" * 60,
        f"{res['symbol']}  |  منبع داده: {res['source']}  |  آخرین کندل: {fmt_time(res['last_time'], tz)}",
        f"روند روزانه: {TREND_FA[tr['1d']]}  |  روند ۴ ساعته: {TREND_FA[tr['4h']]}  "
        f"|  روند کلی مبنا: {TREND_FA[tr['main']]} ({tr['source']})",
        "─" * 60,
    ]
    if not res["setups"]:
        out.append("ترند لاین معتبری (با حداقل ۳ برخورد) در تایم‌فریم‌های بررسی‌شده پیدا نشد.")
    for st in res["setups"]:
        box = (f" | باکس ({st.box_tf}): {fmt_price(st.box['low'])} تا {fmt_price(st.box['high'])}"
               if st.box else "")
        out.append(f"[{st.line_tf}] {stage_text(st)}{box}")
        out.append(f"      آخرین تغییر: {fmt_time(st.stage_time, tz)}")
    fresh = res.get("fresh", [])
    if fresh:
        out.append("─" * 60)
        for s in fresh:
            out.append(signal_text(res["symbol"], s, tr, tz))
            out.append("")
    return "\n".join(out)


def backtest_text(symbol: str, line_tf: str, box_tf: str, sigs: list[Signal], tz: str) -> str:
    out = ["═" * 60, f"بک‌تست {symbol} | ترند لاین {line_tf} | باکس {box_tf}", "─" * 60]
    if not sigs:
        out.append("در این بازه سیگنالی صادر نشد.")
        return "\n".join(out)
    for s in sigs:
        r = f"+{s.rr:.2f}R" if s.outcome == "win" else "-1R" if s.outcome == "loss" else "باز"
        warn = " ⚠️خلاف روند" if s.alignment == "counter" else ""
        out.append(f"{fmt_time(s.known_at, tz)}  {SIDE_FA[s.side]:<12} {s.kind:<9} "
                   f"ورود {fmt_price(s.entry)}  ضرر {fmt_price(s.sl)}  سود {fmt_price(s.tp)}  → {r}{warn}")
    out.append("─" * 60)
    for title, group in summarize(sigs).items():
        if group["n"]:
            out.append(f"{title}: {group['n']} معامله‌ی بسته | برد {group['wins']} | باخت {group['losses']} | "
                       f"وین‌ریت {group['winrate']:.0f}٪ | جمع {group['total_r']:+.2f}R | میانگین {group['avg_r']:+.2f}R")
    return "\n".join(out)


def summarize(sigs: list[Signal]) -> dict:
    def stats(group):
        closed = [s for s in group if s.outcome != "open"]
        r = [s.rr if s.outcome == "win" else -1.0 for s in closed]
        wins = sum(1 for s in closed if s.outcome == "win")
        return {"n": len(closed), "wins": wins, "losses": len(closed) - wins,
                "winrate": 100 * wins / len(closed) if closed else 0,
                "total_r": sum(r), "avg_r": sum(r) / len(r) if r else 0}
    return {
        "همه": stats(sigs),
        "هم‌جهت با روند": stats([s for s in sigs if s.alignment == "aligned"]),
        "خلاف روند": stats([s for s in sigs if s.alignment == "counter"]),
        "تغییر روند (پولبک)": stats([s for s in sigs if s.kind == "reversal"]),
        "برگشت از باکس": stats([s for s in sigs if s.kind == "bounce"]),
    }


# ---------------------------------------------------------------- HTML
def _iso(t: pd.Timestamp, tz: str) -> str:
    return t.tz_convert(ZoneInfo(tz)).strftime("%Y-%m-%d %H:%M")


def chart_data(res: dict, st: Setup, tz: str, bars: int = 160) -> dict:
    df = res["frames"][st.line_tf]
    if st.box is not None:
        df = res["frames"][st.box_tf] if TF_MS[st.box_tf] * 3 >= TF_MS[st.line_tf] else df
    first = st.line_start[0] - pd.Timedelta(milliseconds=TF_MS[st.line_tf] * 10)
    df = df[df["time"] >= first]
    if len(df) > 400:
        df = df.tail(400)
    end = df["time"].iloc[-1]
    sigs = [{
        "side": s.side, "kind": s.kind, "t": _iso(s.time, tz), "end": _iso(end, tz),
        "entry": s.entry, "sl": s.sl, "tp": s.tp, "rr": s.rr, "outcome": s.outcome,
    } for s in st.signals]
    return {
        "title": f"{res['symbol']} · ترند لاین {st.line_tf}" + (f" · باکس {st.box_tf}" if st.box else ""),
        "t": [_iso(x, tz) for x in df["time"]],
        "o": df["open"].round(8).tolist(), "h": df["high"].round(8).tolist(),
        "l": df["low"].round(8).tolist(), "c": df["close"].round(8).tolist(),
        "line": [[_iso(st.line_start[0], tz), st.line_start[1]], [_iso(st.line_end[0], tz), st.line_end[1]]],
        "touches": [[_iso(t, tz), p] for t, p in st.touches],
        "box": None if st.box is None else {
            "t0": _iso(st.box["time"], tz), "t1": _iso(end, tz), "lo": st.box["low"], "hi": st.box["high"]},
        "signals": sigs,
    }


def html_report(results: list[dict], meta: dict, tz: str, fragment: bool = False) -> str:
    sections = []
    charts = []
    for res in results:
        tr = res["trend"]
        chips = "".join(
            f'<span class="chip t-{tr[k]}"><b>{label}</b> {TREND_FA[tr[k]]}</span>'
            for k, label in (("1d", "روزانه"), ("4h", "۴ ساعته")))
        sig_cards = []
        for s in res.get("signals", []):
            cls = "counter" if s.alignment == "counter" else s.side
            sig_cards.append(f"""
      <article class="sig {cls}">
        <header><span class="side {s.side}">{SIDE_FA[s.side]}</span>
          <span class="kind">{KIND_FA[s.kind]}</span>
          <span class="tf">{s.line_tf} → {s.box_tf}</span></header>
        <dl>
          <div><dt>ورود</dt><dd>{fmt_price(s.entry)}</dd></div>
          <div><dt>حد ضرر</dt><dd>{fmt_price(s.sl)}</dd></div>
          <div><dt>حد سود</dt><dd>{fmt_price(s.tp)}</dd></div>
          <div><dt>R:R</dt><dd>{s.rr:.2f}</dd></div>
        </dl>
        <p class="align {s.alignment}">{html.escape(ALIGN_FA[s.alignment])}</p>
        <p class="meta">{fmt_time(s.known_at, tz)} · {OUTCOME_FA[s.outcome]}</p>
      </article>""")
        rows = []
        for st in res["setups"]:
            box = f"{fmt_price(st.box['low'])} – {fmt_price(st.box['high'])}" if st.box else "-"
            rows.append(f"<tr><td>{st.line_tf}</td><td>{'صعودی' if st.kind == 'up' else 'نزولی'}</td>"
                        f"<td>{len(st.touches)}</td><td class='num'>{box}</td>"
                        f"<td class='stage s-{st.stage}'>{html.escape(stage_text(st))}</td>"
                        f"<td class='num'>{fmt_time(st.stage_time, tz)}</td></tr>")
        chart_ids = []
        for st in res["setups"]:
            cid = f"c{len(charts)}"
            charts.append({"id": cid, **chart_data(res, st, tz)})
            chart_ids.append(f'<figure class="chart"><figcaption>{html.escape(charts[-1]["title"])}</figcaption>'
                             f'<div id="{cid}" class="plot"></div></figure>')
        empty = "<p class='empty'>ترند لاین معتبری با حداقل ۳ برخورد پیدا نشد.</p>"
        sig_html = "".join(sig_cards) or "<p class='empty'>فعلاً سیگنالی صادر نشده است.</p>"
        sections.append(f"""
  <section class="symbol">
    <div class="sym-head">
      <h2>{html.escape(res['symbol'])}</h2>
      <div class="chips">{chips}<span class="chip main t-{tr['main']}"><b>روند مبنا</b> {TREND_FA[tr['main']]}</span></div>
    </div>
    <h3>سیگنال‌ها</h3>
    <div class="sigs">{sig_html}</div>
    <h3>وضعیت ترند لاین‌ها</h3>
    <div class="table-wrap"><table>
      <thead><tr><th>تایم‌فریم</th><th>نوع خط</th><th>برخورد</th><th>باکس</th><th>وضعیت</th><th>زمان</th></tr></thead>
      <tbody>{''.join(rows) or f'<tr><td colspan="6">{empty}</td></tr>'}</tbody>
    </table></div>
    {''.join(chart_ids)}
  </section>""")

    badge = f'<span class="badge">{html.escape(meta["badge"])}</span>' if meta.get("badge") else ""
    note = f'<p class="note">{html.escape(meta["note"])}</p>' if meta.get("note") else ""
    body = f"""
<header class="top">
  <div class="brand"><span class="mark" aria-hidden="true"></span>
    <div><h1>دستیار ترند لاین</h1>
    <p class="sub">منبع داده: {html.escape(meta.get('source', '-'))} · ساخته‌شده در {html.escape(meta.get('generated', ''))} (به وقت تهران) {badge}</p></div>
  </div>
  {note}
</header>
<main>{''.join(sections)}
  <section class="legend">
    <h3>راهنمای نمودار</h3>
    <ul>
      <li><i class="k-line"></i>ترند لاین و نقاط برخورد</li>
      <li><i class="k-box"></i>باکس: کندلی که آخرین موج را ساخت، تا انتهای مسیر کشیده شده</li>
      <li><i class="k-entry"></i>ورود</li><li><i class="k-sl"></i>حد ضرر</li><li><i class="k-tp"></i>حد سود</li>
    </ul>
  </section>
</main>
<script>window.CHARTS = {json.dumps(charts, ensure_ascii=False)};</script>
<script src="https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js"></script>
<script>{JS}</script>"""
    head = f"""<title>دستیار ترند لاین</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;500;700;800&family=JetBrains+Mono:wght@400;600&display=swap">
<style>{CSS}</style>"""
    if fragment:
        return head + f'\n<div class="page" dir="rtl" lang="fa">{body}\n</div>'
    return (f'<!doctype html>\n<html lang="fa" dir="rtl"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
            f'{head}</head><body><div class="page">{body}</div></body></html>')


CSS = """
/* Layout: a single reading column of symbol sections; each holds signal cards, a status table and charts. */
:root {
  --bg: #eef1f4; --surface: #ffffff; --ink: #17212b; --muted: #5a6673; --rule: #d5dbe2;
  --accent: #b7791f; --accent-soft: rgba(183,121,31,.14);
  --long: #19805a; --short: #c4412a; --warn: #a35a00; --warn-soft: #fff1dc;
  --grid: rgba(23,33,43,.07);
  --f-body: "Vazirmatn", "Tahoma", system-ui, sans-serif;
  --f-num: "JetBrains Mono", ui-monospace, "SFMono-Regular", Menlo, monospace;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg: #0e1318; --surface: #151c23; --ink: #e5e9ee; --muted: #94a1ae; --rule: #26313c;
  --accent: #e3a646; --accent-soft: rgba(227,166,70,.16);
  --long: #3fc28f; --short: #f0745a; --warn: #f2b25c; --warn-soft: rgba(242,178,92,.12);
  --grid: rgba(229,233,238,.07); color-scheme: dark; } }
:root[data-theme="dark"] {
  --bg: #0e1318; --surface: #151c23; --ink: #e5e9ee; --muted: #94a1ae; --rule: #26313c;
  --accent: #e3a646; --accent-soft: rgba(227,166,70,.16);
  --long: #3fc28f; --short: #f0745a; --warn: #f2b25c; --warn-soft: rgba(242,178,92,.12);
  --grid: rgba(229,233,238,.07); color-scheme: dark; }
* { box-sizing: border-box; }
body { background: var(--bg); color: var(--ink); font-family: var(--f-body); margin: 0; }
.page { direction: rtl; max-width: 1080px; margin: 0 auto; line-height: 1.7;
  padding-block: 28px 48px; padding-left: max(16px, env(safe-area-inset-left, 0px));
  padding-right: max(16px, env(safe-area-inset-right, 0px)); display: grid; gap: 28px; font-family: var(--f-body); }
h1, h2, h3 { text-wrap: balance; margin: 0; }
h1 { font-size: 1.6rem; font-weight: 800; letter-spacing: -.01em; }
h2 { font-size: 1.35rem; font-weight: 800; font-family: var(--f-num); direction: ltr; }
h3 { font-size: .95rem; font-weight: 700; color: var(--muted); }
.top { display: grid; gap: 12px; }
.brand { display: flex; gap: 14px; align-items: center; }
.mark { width: 40px; height: 40px; flex: none; border-radius: 8px; background:
  linear-gradient(160deg, transparent 47%, var(--ink) 48%, var(--ink) 53%, transparent 54%),
  linear-gradient(var(--accent-soft), var(--accent-soft)) 8px 18px / 18px 10px no-repeat, var(--surface);
  border: 1px solid var(--rule); }
.sub { margin: 0; color: var(--muted); font-size: .85rem; }
.badge { display: inline-block; margin-inline-start: 6px; padding: 0 8px; border-radius: 99px;
  background: var(--warn-soft); color: var(--warn); font-weight: 700; font-size: .75rem; }
.note { margin: 0; max-width: 68ch; color: var(--muted); font-size: .9rem; }
main { display: grid; gap: 28px; }
.symbol { display: grid; gap: 14px; background: var(--surface); border: 1px solid var(--rule);
  border-radius: 12px; padding: 20px; min-width: 0; }
.sym-head { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip { font-size: .8rem; padding: 3px 10px; border-radius: 99px; border: 1px solid var(--rule); color: var(--muted); }
.chip b { color: var(--ink); font-weight: 700; margin-inline-end: 4px; }
.chip.t-up { border-color: var(--long); color: var(--long); }
.chip.t-down { border-color: var(--short); color: var(--short); }
.chip.main { background: var(--bg); }
.sigs { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr)); }
.sig { border: 1px solid var(--rule); border-radius: 10px; padding: 14px; display: grid; gap: 8px; min-width: 0;
  border-inline-start: 4px solid var(--rule); }
.sig.long { border-inline-start-color: var(--long); }
.sig.short { border-inline-start-color: var(--short); }
.sig.counter { border-inline-start-color: var(--warn); background: var(--warn-soft); }
.sig header { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: baseline; }
.side { font-weight: 800; }
.side.long { color: var(--long); } .side.short { color: var(--short); }
.kind { font-size: .8rem; color: var(--muted); }
.tf { font-family: var(--f-num); font-size: .75rem; color: var(--muted); margin-inline-start: auto; direction: ltr; }
.sig dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 14px; margin: 0; }
.sig dt { font-size: .72rem; color: var(--muted); letter-spacing: .02em; }
.sig dd { margin: 0; font-family: var(--f-num); font-size: .85rem; font-variant-numeric: tabular-nums; direction: ltr; text-align: right; overflow-wrap: anywhere; }
.align { margin: 0; font-size: .85rem; }
.align.counter { color: var(--warn); font-weight: 700; }
.align.aligned { color: var(--long); }
.meta { margin: 0; font-size: .78rem; color: var(--muted); }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: .85rem; }
th, td { text-align: right; padding: 8px 10px; border-bottom: 1px solid var(--rule); vertical-align: top; }
th { font-size: .75rem; color: var(--muted); font-weight: 600; white-space: nowrap; }
td.num { font-family: var(--f-num); font-variant-numeric: tabular-nums; direction: ltr; text-align: right; white-space: nowrap; font-size: .8rem; }
td.stage { min-width: 220px; }
.s-reversal_signal, .s-bounce_signal { font-weight: 700; }
.s-box_broken, .s-bounce_touch, .s-bounce_pin, .s-line_broken { color: var(--accent); }
.chart { margin: 0; display: grid; gap: 6px; min-width: 0; }
.chart figcaption { font-size: .85rem; font-weight: 700; }
.plot { width: 100%; height: 420px; direction: ltr; }
.empty { color: var(--muted); margin: 0; font-size: .9rem; }
.legend ul { list-style: none; padding: 0; margin: 8px 0 0; display: flex; flex-wrap: wrap; gap: 8px 20px; font-size: .85rem; color: var(--muted); }
.legend i { display: inline-block; width: 18px; height: 10px; margin-inline-end: 6px; vertical-align: middle; border-radius: 2px; }
.k-line { border-top: 2px solid var(--ink); height: 0 !important; }
.k-box { background: var(--accent-soft); border: 1px solid var(--accent); }
.k-entry { border-top: 2px dashed var(--ink); height: 0 !important; }
.k-sl { border-top: 2px solid var(--short); height: 0 !important; }
.k-tp { border-top: 2px solid var(--long); height: 0 !important; }
@media (max-width: 560px) { .plot { height: 340px; } .symbol { padding: 14px; } }
"""

JS = r"""
(function () {
  function v(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function draw() {
    if (!window.Plotly) return;
    var ink = v('--ink'), muted = v('--muted'), grid = v('--grid'), surface = v('--surface');
    var accent = v('--accent'), soft = v('--accent-soft'), long = v('--long'), short = v('--short');
    (window.CHARTS || []).forEach(function (c) {
      var el = document.getElementById(c.id); if (!el) return;
      var traces = [{
        type: 'candlestick', x: c.t, open: c.o, high: c.h, low: c.l, close: c.c, name: 'قیمت',
        increasing: { line: { color: long, width: 1 }, fillcolor: long },
        decreasing: { line: { color: short, width: 1 }, fillcolor: short }, hoverinfo: 'x+y'
      }, {
        type: 'scatter', mode: 'lines', x: c.line.map(function (p) { return p[0]; }),
        y: c.line.map(function (p) { return p[1]; }), line: { color: ink, width: 2 }, name: 'ترند لاین', hoverinfo: 'skip'
      }, {
        type: 'scatter', mode: 'markers', x: c.touches.map(function (p) { return p[0]; }),
        y: c.touches.map(function (p) { return p[1]; }), name: 'برخورد',
        marker: { color: surface, size: 9, line: { color: ink, width: 2 } }
      }];
      var shapes = [];
      if (c.box) shapes.push({ type: 'rect', x0: c.box.t0, x1: c.box.t1, y0: c.box.lo, y1: c.box.hi,
        fillcolor: soft, line: { color: accent, width: 1 }, layer: 'below' });
      c.signals.forEach(function (s) {
        [[s.entry, ink, 'dash'], [s.sl, short, 'solid'], [s.tp, long, 'solid']].forEach(function (l) {
          shapes.push({ type: 'line', x0: s.t, x1: s.end, y0: l[0], y1: l[0], line: { color: l[1], width: 1.5, dash: l[2] } });
        });
        traces.push({ type: 'scatter', mode: 'markers+text', x: [s.t], y: [s.entry],
          text: [s.side === 'long' ? 'لانگ' : 'شورت'], textposition: s.side === 'long' ? 'bottom center' : 'top center',
          textfont: { color: s.side === 'long' ? long : short, size: 12 },
          marker: { symbol: s.side === 'long' ? 'triangle-up' : 'triangle-down', size: 13, color: s.side === 'long' ? long : short },
          name: 'ورود', hoverinfo: 'y' });
      });
      Plotly.react(el, traces, {
        paper_bgcolor: surface, plot_bgcolor: surface, font: { color: muted, family: 'Vazirmatn, Tahoma, sans-serif', size: 11 },
        margin: { l: 10, r: 64, t: 10, b: 36 }, showlegend: false, shapes: shapes, dragmode: 'pan',
        xaxis: { rangeslider: { visible: false }, gridcolor: grid, linecolor: grid, type: 'date' },
        yaxis: { side: 'right', gridcolor: grid, linecolor: grid, tickformat: ',.6~g' }
      }, { displayModeBar: false, responsive: true, scrollZoom: true });
    });
  }
  draw();
  try {
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', draw);
    new MutationObserver(draw).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  } catch (e) {}
})();
"""

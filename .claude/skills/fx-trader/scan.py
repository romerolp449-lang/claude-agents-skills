"""fx scanner: finds setups on currency pairs, long and short.

  python scan.py daily  [--pairs EURUSD,GBPJPY] [--all]   daily closes -> fx/watchlist.json
  python scan.py orb    [--session london|newyork] [--minutes 30] [--now "YYYY-MM-DD HH:MM"]

Daily setups (per pair, both directions):
  breakout20  close above the prior 20-day closing high (long) / below the low (short)
  trend       close above SMA20 above SMA50 (long) / below both (short)
  rsi         RSI14 under 30 (oversold) / over 70 (overbought); "bounce" when it
              crosses back through 30 / 70 on the last bar
Opening-range breakout (5-minute bars): the first N minutes of the London or
New York session; a hit is a completed bar that CLOSED outside the range.
"""

import argparse
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402


def daily_setups(pair, b):
    closes = [x["c"] for x in b]
    if len(closes) < 55:
        return [], {}
    c = closes[-1]
    hits = []
    prior = closes[-21:-1]
    if c > max(prior):
        hits.append(("breakout20", "long", max(prior)))
    if c < min(prior):
        hits.append(("breakout20", "short", min(prior)))
    s20, s50 = fx.sma(closes, 20), fx.sma(closes, 50)
    if c > s20 > s50:
        hits.append(("trend", "long", s20))
    elif c < s20 < s50:
        hits.append(("trend", "short", s20))
    r_now, r_prev = fx.rsi(closes, 14), fx.rsi(closes[:-1], 14)
    if r_now is not None:
        if r_now < 30:
            hits.append(("oversold", "long", None))
        elif r_now > 70:
            hits.append(("overbought", "short", None))
        if r_prev is not None and r_prev < 30 <= r_now:
            hits.append(("oversold-bounce", "long", None))
        if r_prev is not None and r_prev > 70 >= r_now:
            hits.append(("overbought-fade", "short", None))
    a = fx.atr(b, 14)
    info = {"close": c, "sma20": s20, "sma50": s50, "rsi14": r_now,
            "atr_pips": round(fx.to_pips(pair, a), 1) if a else None}
    return hits, info


def cmd_daily(args, cfg):
    pairs = fx.PAIRS if args.all else ([fx.norm_pair(p) for p in args.pairs.split(",")] if args.pairs else cfg["pairs"])
    out, failed = [], []
    print("Daily scan of %d pairs (%s daily closes)..." % (len(pairs), args.source), file=sys.stderr)
    for p in pairs:
        try:
            b = fx.bars(p, "1d", args.source, cfg)
        except fx.DataError as e:
            failed.append("%s (%s)" % (p, e))
            continue
        hits, info = daily_setups(p, b)
        for setup, side, level in hits:
            out.append({"pair": p, "setup": setup, "side": side,
                        "level": fx.rnd(p, level) if level else None,
                        "close": fx.rnd(p, info["close"]),
                        "rsi14": round(info["rsi14"], 1) if info["rsi14"] is not None else None,
                        "atr_pips": info["atr_pips"]})
    now = fx.now_utc(args.now)
    print("Daily scan, %s. %d of %d pairs fetched." % (fx.fmt_ny(now), len(pairs) - len(failed), len(pairs)))
    for f in failed:
        print("  skipped " + f)
    if not out:
        print("No setups.")
    for h in out:
        lvl = (" level %s" % h["level"]) if h["level"] else ""
        print("  %-7s %-16s %-5s close %s%s  RSI %s  ATR %s pips" % (
            h["pair"], h["setup"], h["side"].upper(), h["close"], lvl, h["rsi14"], h["atr_pips"]))
    fx.save_json(fx.path("watchlist.json"), {"mode": "daily", "time": now.isoformat(), "hits": out})
    print("Wrote %s (%d hits)." % (fx.path("watchlist.json"), len(out)))
    print("A scan lists charts that match a rule, not trades to take. Next: /fx-news, then /fx-entry PAIR.")
    return 0


def pick_session(now):
    act = fx.active_sessions(now)
    for s in ("newyork", "london"):
        if s in act:
            return s
    return "london"


def cmd_orb(args, cfg):
    now = fx.now_utc(args.now)
    if not fx.market_open(now):
        print("Forex market closed (%s). Next open %s." % (fx.fmt_ny(now), fx.fmt_ny(fx.next_open(now))))
        print("Showing the last completed session instead.")
    session = args.session or pick_session(now)
    pairs = [fx.norm_pair(p) for p in args.pairs.split(",")] if args.pairs else cfg["pairs"]
    out = []
    for p in pairs:
        try:
            b = fx.bars(p, "5m", args.source, cfg)
        except fx.DataError as e:
            print("  skipped %s (%s)" % (p, e))
            continue
        ref = now if fx.market_open(now) else fx.utc_from_ts(b[-1]["t"] + 300)
        rng = fx.opening_range(b, session, ref, args.minutes)
        if not rng:
            print("  %s: %s opening range not complete yet" % (p, session))
            continue
        end_ts = fx.datetime.fromisoformat(rng["end"]).timestamp()
        after = [x for x in b if end_ts <= x["t"] and x["t"] + 300 <= ref.timestamp()]
        hit = None
        for x in after:
            if x["c"] > rng["high"]:
                hit = ("long", x)
                break
            if x["c"] < rng["low"]:
                hit = ("short", x)
                break
        width = fx.to_pips(p, rng["high"] - rng["low"])
        if hit:
            side, x = hit
            out.append({"pair": p, "setup": "orb-" + session, "side": side, "close": fx.rnd(p, x["c"]),
                        "range_high": fx.rnd(p, rng["high"]), "range_low": fx.rnd(p, rng["low"]),
                        "range_pips": round(width, 1),
                        "time": fx.fmt_ny(fx.utc_from_ts(x["t"] + 300))})
    print("ORB scan, %s session, first %d min, %s." % (session, args.minutes, fx.fmt_ny(now)))
    if not out:
        print("No breakouts.")
    for h in out:
        print("  %-7s %-5s closed %s outside %s-%s (%.1f pips wide) at %s" % (
            h["pair"], h["side"].upper(), h["close"], h["range_low"], h["range_high"], h["range_pips"], h["time"]))
    fx.save_json(fx.path("watchlist.json"), {"mode": "orb", "session": session, "time": now.isoformat(), "hits": out})
    print("Wrote %s (%d hits). Next: /fx-news, then /fx-entry PAIR." % (fx.path("watchlist.json"), len(out)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("daily", "orb"):
        s = sub.add_parser(name)
        s.add_argument("--pairs")
        s.add_argument("--source", default=None, choices=["yahoo", "mt5"])
        s.add_argument("--now")
        if name == "daily":
            s.add_argument("--all", action="store_true", help="all 28 majors and crosses")
        else:
            s.add_argument("--session", choices=["london", "newyork", "tokyo", "sydney"])
            s.add_argument("--minutes", type=int, default=30)
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    args.source = args.source or cfg["data_source"]
    return cmd_daily(args, cfg) if args.cmd == "daily" else cmd_orb(args, cfg)


if __name__ == "__main__":
    sys.exit(main())

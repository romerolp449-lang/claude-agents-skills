"""fx entry timer: tells you the moment a pair breaks its session opening range.

  python entry.py check EURUSD [--session london] [--minutes 30] [--side both|long|short]
                               [--level 1.0850] [--write] [--now "YYYY-MM-DD HH:MM"]

Builds the opening range of the session (first 30 minutes by default) from
5-minute bars, then calls the entry on the first COMPLETED bar that closes
above the range high (long) or below the range low (short). With --level the
trigger is that price instead (a close through it, in --side's direction).
States: closed, forming, waiting, triggered, expired. Never places an order.
--write saves fx/entry.json for /fx-plan.
"""

import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402


def evaluate(pair, b, session, minutes, side, level, now, flat_by):
    if not fx.instrument_open(pair, now):
        if fx.market_open(now):
            return {"state": "closed", "msg": "%s daily break (17:00-18:00 NY)." % pair}
        return {"state": "closed", "msg": "Forex market closed. Next open %s." % fx.fmt_ny(fx.next_open(now))}
    rng = fx.opening_range(b, session, now, minutes)
    s_start, s_end = fx.session_window(session, now)
    if rng is None:
        if s_start and now < s_start:
            return {"state": "forming", "msg": "%s session has not opened yet (opens %s)." % (session, fx.fmt_ny(s_start))}
        return {"state": "forming", "msg": "%s opening range still forming (first %d min)." % (session, minutes)}
    end_ts = datetime.fromisoformat(rng["end"]).timestamp()
    done = [x for x in b if x["t"] >= end_ts and x["t"] + 300 <= now.timestamp()]
    hi = level if (level and side == "long") else rng["high"]
    lo = level if (level and side == "short") else rng["low"]
    fh, fm = (int(v) for v in flat_by.split(":"))
    ny_now = fx.ny(now)
    cutoff = ny_now.replace(hour=fh, minute=fm, second=0, microsecond=0)
    for x in done:
        bar_end = fx.utc_from_ts(x["t"] + 300)
        if s_end and bar_end > s_end:
            break
        if side in ("both", "long") and x["c"] > hi:
            return {"state": "triggered", "side": "long", "price": x["c"], "time": bar_end.isoformat(),
                    "range": rng, "trigger_level": hi,
                    "msg": "LONG triggered: 5m bar closed %s above %s at %s." % (
                        fx.rnd(pair, x["c"]), fx.rnd(pair, hi), fx.fmt_ny(bar_end))}
        if side in ("both", "short") and x["c"] < lo:
            return {"state": "triggered", "side": "short", "price": x["c"], "time": bar_end.isoformat(),
                    "range": rng, "trigger_level": lo,
                    "msg": "SHORT triggered: 5m bar closed %s below %s at %s." % (
                        fx.rnd(pair, x["c"]), fx.rnd(pair, lo), fx.fmt_ny(bar_end))}
    if (s_end and now >= s_end) or ny_now >= cutoff:
        return {"state": "expired", "range": rng, "msg": "No breakout before the %s session ended / flat-by %s." % (session, flat_by)}
    last = b[-1]["c"]
    parts = []
    if side in ("both", "long"):
        parts.append("%.1f pips below the long trigger %s" % (fx.to_pips(pair, hi - last), fx.rnd(pair, hi)))
    if side in ("both", "short"):
        parts.append("%.1f pips above the short trigger %s" % (fx.to_pips(pair, last - lo), fx.rnd(pair, lo)))
    return {"state": "waiting", "range": rng, "last": last,
            "msg": "Waiting. Last %s: %s." % (fx.rnd(pair, last), "; ".join(parts))}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("pair")
    c.add_argument("--session", choices=list(fx.SESSIONS))
    c.add_argument("--minutes", type=int, default=30)
    c.add_argument("--side", default="both", choices=["both", "long", "short"])
    c.add_argument("--level", type=float)
    c.add_argument("--source", choices=["yahoo", "mt5"])
    c.add_argument("--write", action="store_true")
    c.add_argument("--now")
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    pair = fx.norm_pair(args.pair)
    now = fx.now_utc(args.now)
    session = args.session
    if not session:
        act = fx.active_sessions(now)
        session = "newyork" if "newyork" in act else "london"
    try:
        b = fx.bars(pair, "5m", args.source or cfg["data_source"], cfg)
    except fx.DataError as e:
        print("Data error: %s" % e)
        return 2
    r = evaluate(pair, b, session, args.minutes, args.side, args.level, now, cfg.get("flat_by", "16:50"))
    print("%s  %s session  %s" % (pair, session, fx.fmt_ny(now)))
    if r.get("range"):
        rg = r["range"]
        print("Opening range %s - %s (%.1f pips, mid %s)" % (
            fx.rnd(pair, rg["low"]), fx.rnd(pair, rg["high"]), fx.to_pips(pair, rg["high"] - rg["low"]),
            fx.rnd(pair, rg["mid"])))
    print(r["msg"])
    if args.write and r["state"] == "triggered":
        fx.save_json(fx.path("entry.json"), {"pair": pair, "session": session, "side": r["side"],
                                             "price": fx.rnd(pair, r["price"]), "time": r["time"],
                                             "range": r["range"], "trigger_level": r["trigger_level"]})
        print("Wrote %s. Next: /fx-plan." % fx.path("entry.json"))
    if fx.is_metal(pair) and (args.source or cfg["data_source"]) != "mt5":
        print("NOTE: %s here is Yahoo's %s FUTURES, a few dollars from spot. Use these signals as a "
              "heads-up only; re-run with --source mt5 before planning a trade." % (pair, fx.YAHOO_PROXY[pair]))
    else:
        print("Free Yahoo bars are delayed; your MT5 price is the one that fills.")
    return 0 if r["state"] == "triggered" else 1


if __name__ == "__main__":
    sys.exit(main())

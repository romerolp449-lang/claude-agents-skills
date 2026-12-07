"""fx alerts: sessions clock, quotes, and alerts that ring once.

  python alerts.py clock                         Forex open?  which sessions?  rollover? week close?
  python alerts.py quote EURUSD GBPJPY [--source mt5]
  python alerts.py add --from-plan               stop, target and flat-by from fx/plan.json
  python alerts.py add --pair EURUSD --above 1.0900 | --below 1.0800
  python alerts.py add --at 16:50 --label "flat by"   (New York time, today)
  python alerts.py add --session london          rings when that session opens
  python alerts.py check                         exit 0 = something rang
  python alerts.py list | reset ID | clear
"""

import argparse
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402


def store():
    return fx.load_json(fx.path("state", "alerts.json"), {"alerts": []}) or {"alerts": []}


def save(s):
    fx.save_json(fx.path("state", "alerts.json"), s)


def cmd_clock(now):
    print("%s  (UTC %s)" % (fx.fmt_ny(now), now.strftime("%H:%M")))
    if not fx.market_open(now):
        print("Forex CLOSED (weekend). Opens %s (Sydney/Wellington)." % fx.fmt_ny(fx.next_open(now)))
        return 1
    act = fx.active_sessions(now)
    print("Forex OPEN. Sessions now: %s" % (", ".join(act) or "none (between sessions)"))
    if "london" in act and "newyork" in act:
        print("London / New York overlap: the most liquid hours of the day.")
    for name in fx.SESSIONS:
        s, e = fx.session_window(name, now)
        if s:
            if now < s:
                state = "opens %s" % fx.fmt_ny(s)
            elif now < e:
                state = "open until %s" % fx.fmt_ny(e)
            else:
                ns, _ = fx.session_window(name, s + timedelta(days=1, hours=1))
                state = "closed at %s" % fx.fmt_ny(e)
            print("  %-8s %s" % (name, state))
    if fx.near_rollover(now):
        print("ROLLOVER window (17:00 NY): spreads are wide, swaps are charged. Avoid new trades.")
    m = fx.minutes_to_week_close(now)
    if m < 24 * 60:
        print("Week closes in %.0f min (Friday 17:00 NY). Weekend gaps can jump your stop." % m)
    return 0


def cmd_quote(pairs, source, cfg):
    for p in pairs:
        try:
            q = fx.quote(p, source, cfg)
        except (fx.DataError, ValueError) as e:
            print("  %-7s error: %s" % (p, e))
            continue
        print("  %-7s bid %s  ask %s  spread %.1f pips  %s  [%s]" % (
            fx.norm_pair(p), fx.rnd(p, q["bid"]), fx.rnd(p, q["ask"]), q["spread_pips"],
            fx.fmt_ny(fx.utc_from_ts(q["time"])), q["source"]))
    print("Yahoo quotes are free and delayed; your MT5 price is the one that fills.")
    return 0


def cmd_add(args, now):
    s = store()
    new = []
    if args.from_plan:
        p = fx.load_json(fx.path("plan.json"))
        if not p:
            print("No fx/plan.json.")
            return 2
        long_ = p["side"] == "long"
        new.append({"id": "%s-stop" % p["pair"].lower(), "pair": p["pair"], "kind": "below" if long_ else "above",
                    "level": p["stop"], "label": "STOP %s" % p["stop"]})
        new.append({"id": "%s-target" % p["pair"].lower(), "pair": p["pair"], "kind": "above" if long_ else "below",
                    "level": p["target"], "label": "TARGET %s" % p["target"]})
        new.append({"id": "flat-by", "kind": "time", "at": p.get("flat_by", "16:50"), "label": "flat by %s NY" % p.get("flat_by")})
    if args.pair and (args.above or args.below):
        k = "above" if args.above else "below"
        lvl = args.above or args.below
        new.append({"id": "%s-%s-%s" % (fx.norm_pair(args.pair).lower(), k, lvl), "pair": fx.norm_pair(args.pair),
                    "kind": k, "level": lvl, "label": "%s %s %s" % (fx.norm_pair(args.pair), k, lvl)})
    if args.at:
        new.append({"id": "time-%s" % args.at.replace(":", ""), "kind": "time", "at": args.at, "label": args.label or args.at})
    if args.session:
        new.append({"id": "open-%s" % args.session, "kind": "session", "session": args.session,
                    "label": "%s session open" % args.session})
    if not new:
        print("Nothing to add.")
        return 2
    ids = {a["id"] for a in new}
    s["alerts"] = [a for a in s["alerts"] if a["id"] not in ids]
    for a in new:
        a["created"] = now.isoformat()
        a["fired"] = None
        if a["kind"] == "time":
            a["day"] = fx.ny(now).date().isoformat()
        s["alerts"].append(a)
        print("  added %s: %s" % (a["id"], a["label"]))
    save(s)
    return 0


def cmd_check(source, cfg, now):
    s = store()
    rang = []
    cache = {}
    for a in s["alerts"]:
        if a.get("fired"):
            continue
        hit = False
        if a["kind"] in ("above", "below"):
            if a["pair"] not in cache:
                try:
                    cache[a["pair"]] = fx.quote(a["pair"], source, cfg)
                except fx.DataError as e:
                    print("  %s: no price (%s)" % (a["pair"], e))
                    cache[a["pair"]] = None
            q = cache[a["pair"]]
            if q:
                hit = q["mid"] >= a["level"] if a["kind"] == "above" else q["mid"] <= a["level"]
                a["last"] = q["mid"]
        elif a["kind"] == "time":
            h, m = (int(v) for v in a["at"].split(":"))
            t = fx.ny(now)
            hit = t.date().isoformat() >= a["day"] and (t.hour, t.minute) >= (h, m)
        elif a["kind"] == "session":
            hit = a["session"] in fx.active_sessions(now)
        if hit:
            a["fired"] = now.isoformat()
            rang.append(a)
    save(s)
    for a in rang:
        extra = (" (price %s)" % fx.rnd(a["pair"], a["last"])) if a.get("last") else ""
        print("ALERT  %s  %s%s" % (fx.fmt_ny(now), a["label"], extra))
    if not rang:
        print("No alerts rang (%d waiting)." % sum(1 for a in s["alerts"] if not a.get("fired")))
    return 0 if rang else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["clock", "quote", "add", "check", "list", "reset", "clear"])
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--from-plan", action="store_true")
    ap.add_argument("--pair")
    ap.add_argument("--above", type=float)
    ap.add_argument("--below", type=float)
    ap.add_argument("--at")
    ap.add_argument("--label")
    ap.add_argument("--session", choices=list(fx.SESSIONS))
    ap.add_argument("--source", choices=["yahoo", "mt5"])
    ap.add_argument("--now")
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    now = fx.now_utc(args.now)
    source = args.source or cfg["data_source"]
    if args.cmd == "clock":
        return cmd_clock(now)
    if args.cmd == "quote":
        return cmd_quote(args.rest or cfg["pairs"][:5], source, cfg)
    if args.cmd == "add":
        return cmd_add(args, now)
    if args.cmd == "check":
        return cmd_check(source, cfg, now)
    s = store()
    if args.cmd == "list":
        for a in s["alerts"]:
            print("  %-24s %-30s %s" % (a["id"], a["label"], "rang %s" % a["fired"][:16] if a.get("fired") else "waiting"))
        if not s["alerts"]:
            print("No alerts.")
    elif args.cmd == "reset":
        for a in s["alerts"]:
            if a["id"] in args.rest:
                a["fired"] = None
        save(s)
        print("Reset.")
    elif args.cmd == "clear":
        save({"alerts": []})
        print("Cleared.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

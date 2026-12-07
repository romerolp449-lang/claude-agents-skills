"""fx exit planner: stop and target before you enter, long or short.

  python plan.py make [--pair EURUSD --side long --entry 1.0850]
                      [--stop mid|range|atr:1.5|pips:15|price:1.0820] [--target 2R|price:1.0900]
                      [--now "YYYY-MM-DD HH:MM"]

Reads fx/entry.json when --pair/--side/--entry are not given.
Stop modes: mid (opening-range midpoint, default), range (other side of the
range), atr:K (K x 14-bar ATR of 5-minute bars), pips:N, price:P.
Target: a multiple of the risk (2R default) or price:P.
Refuses a stop on the wrong side, a target on the wrong side, or a stop too
tight to survive the spread (under 3x the spread or under 5 pips).
Writes fx/plan.json for /fx-replay, /fx-size and /fx-alerts.
"""

import argparse
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402


def round_away(pair, price, side, which):
    """Round the stop away from the entry and the target toward it (conservative)."""
    d = fx.digits(pair)
    f = 10 ** d
    if (which == "stop" and side == "long") or (which == "target" and side == "short"):
        return math.floor(price * f + 1e-9) / f
    return math.ceil(price * f - 1e-9) / f


def make_plan(pair, side, entry, stop_mode, target_mode, spread_pips, rng=None, atr_val=None):
    sgn = 1 if side == "long" else -1
    kind, _, arg = stop_mode.partition(":")
    if kind == "mid":
        if not rng:
            raise ValueError("stop mid needs the opening range from fx/entry.json")
        stop = rng["mid"]
    elif kind == "range":
        if not rng:
            raise ValueError("stop range needs the opening range from fx/entry.json")
        stop = rng["low"] if side == "long" else rng["high"]
    elif kind == "atr":
        if not atr_val:
            raise ValueError("no ATR available")
        stop = entry - sgn * float(arg or 1.5) * atr_val
    elif kind == "pips":
        stop = entry - sgn * float(arg) * fx.pip_size(pair)
    elif kind == "price":
        stop = float(arg)
    else:
        raise ValueError("unknown stop mode %r" % stop_mode)
    stop = round_away(pair, stop, side, "stop")
    risk = (entry - stop) * sgn
    if risk <= 0:
        raise ValueError("stop %s is on the wrong side of the %s entry %s" % (stop, side, entry))
    stop_pips = fx.to_pips(pair, risk)
    min_pips = fx.min_stop_pips(pair, spread_pips)
    if stop_pips < min_pips - 1e-9:
        raise ValueError("stop is %.1f pips away: under the minimum %.1f for %s (3x spread %.1f). "
                         "It would be hit by noise." % (stop_pips, min_pips, pair, spread_pips))
    tk, _, targ = target_mode.partition(":")
    if target_mode.upper().endswith("R"):
        rmult = float(target_mode[:-1])
        target = entry + sgn * rmult * risk
    elif tk == "price":
        target = float(targ)
    else:
        raise ValueError("unknown target %r" % target_mode)
    target = round_away(pair, target, side, "target")
    reward = (target - entry) * sgn
    if reward <= 0:
        raise ValueError("target %s is on the wrong side of the %s entry %s" % (target, side, entry))
    return {"pair": pair, "side": side, "entry": fx.rnd(pair, entry), "stop": fx.rnd(pair, stop),
            "target": fx.rnd(pair, target), "stop_pips": round(stop_pips, 1),
            "target_pips": round(fx.to_pips(pair, reward), 1), "reward_risk": round(reward / risk, 2),
            "stop_mode": stop_mode, "target_mode": target_mode, "spread_pips": spread_pips,
            "range": rng}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--pair")
    m.add_argument("--side", choices=["long", "short"])
    m.add_argument("--entry", type=float)
    m.add_argument("--stop", default="mid")
    m.add_argument("--target", default="2R")
    m.add_argument("--source", choices=["yahoo", "mt5"])
    m.add_argument("--now")
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    e = fx.load_json(fx.path("entry.json"), {}) or {}
    pair = fx.norm_pair(args.pair or e.get("pair") or "")
    side = args.side or e.get("side")
    entry = args.entry or e.get("price")
    if not (pair and side and entry):
        print("Need --pair, --side and --entry (or a triggered fx/entry.json from /fx-entry).")
        return 2
    rng = e.get("range") if e.get("pair") == pair else None
    atr_val = None
    if args.stop.startswith("atr"):
        try:
            atr_val = fx.atr(fx.bars(pair, "5m", args.source or cfg["data_source"], cfg)[-200:], 14)
        except fx.DataError as err:
            print("Data error: %s" % err)
            return 2
    try:
        p = make_plan(pair, side, float(entry), args.stop, args.target, fx.spread_guess(cfg, pair), rng, atr_val)
    except ValueError as err:
        print("REFUSED: %s" % err)
        return 1
    p["flat_by"] = cfg.get("flat_by", "16:50")
    p["created"] = fx.now_utc(args.now).isoformat()
    fx.save_json(fx.path("plan.json"), p)
    arrow = "BUY" if side == "long" else "SELL"
    print("%s %s at %s" % (arrow, pair, p["entry"]))
    print("  stop    %s  (%s pips, %s)" % (p["stop"], p["stop_pips"], p["stop_mode"]))
    print("  target  %s  (%s pips, %s)" % (p["target"], p["target_pips"], p["target_mode"]))
    print("  reward:risk %s : 1   flat by %s NY" % (p["reward_risk"], p["flat_by"]))
    if p["reward_risk"] < cfg["min_reward_risk"]:
        print("  note: under your minimum reward:risk %s; /fx-risk will block it." % cfg["min_reward_risk"])
    print("Wrote %s. Next: /fx-replay to test the odds, then /fx-size." % fx.path("plan.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

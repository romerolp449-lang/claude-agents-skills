"""fx time machine: the odds of a plan before you risk a dollar.

  python replay.py run [--sims 10000] [--seed 19] [--until 16:50] [--write] [--json]

Reads fx/plan.json. Two views:
  Monte Carlo  rebuilds the rest of the day N times from the pair's own
               5-minute bars of the last 60 days (each simulated bar is a real
               bar's open-to-high/low/close moves, drawn at random), starting at
               the entry, until flat-by. Counts target first, stop first, or
               neither by flat-by, and where the price sits at flat-by.
               If a bar touches both, the stop is counted (conservative).
  History      re-runs the same rule on every past session in the data: the
               same session's opening range, the first close outside it in the
               plan's direction, the same stop mode and R target.
Prints the odds, the average R and one plain verdict.
"""

import argparse
import json
import os
import random
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402
import plan as planmod  # noqa: E402


def bar_moves(b):
    out = []
    for x in b:
        o = x["o"]
        if o:
            out.append(((x["h"] - o) / o, (x["l"] - o) / o, (x["c"] - o) / o))
    return out


def simulate(moves, entry, stop, target, side, nbars, sims, seed):
    rng = random.Random(seed)
    win = loss = neither = 0
    rs = []
    risk = abs(entry - stop)
    finals = []
    for _ in range(sims):
        p = entry
        res = None
        for _ in range(nbars):
            mh, ml, mc = moves[rng.randrange(len(moves))]
            hi, lo, c = p * (1 + mh), p * (1 + ml), p * (1 + mc)
            if side == "long":
                if lo <= stop:
                    res = -1.0
                    break
                if hi >= target:
                    res = (target - entry) / risk
                    break
            else:
                if hi >= stop:
                    res = -1.0
                    break
                if lo <= target:
                    res = (entry - target) / risk
                    break
            p = c
        if res is None:
            neither += 1
            res = ((p - entry) if side == "long" else (entry - p)) / risk
            finals.append(res)
        elif res < 0:
            loss += 1
        else:
            win += 1
        rs.append(res)
    return {"target_first": win / sims, "stop_first": loss / sims, "neither": neither / sims,
            "avg_r": sum(rs) / sims, "sims": sims,
            "neither_avg_r": (sum(finals) / len(finals)) if finals else 0.0}


def history(pair, b, plan, session, minutes, flat_by, spread):
    days = sorted({fx.ny(fx.utc_from_ts(x["t"])).date() for x in b})
    out = []
    fh, fm = (int(v) for v in flat_by.split(":"))
    for d in days:
        probe = datetime(d.year, d.month, d.day, 12, 0, tzinfo=fx.NY).astimezone(fx.UTC)
        if probe.weekday() >= 5:
            continue
        s, e = fx.session_window(session, probe)
        if not s:
            continue
        rng = fx.opening_range(b, session, s + timedelta(minutes=minutes, seconds=1), minutes)
        if not rng:
            continue
        cutoff = datetime(d.year, d.month, d.day, fh, fm, tzinfo=fx.NY).astimezone(fx.UTC)
        end_ts = (s + timedelta(minutes=minutes)).timestamp()
        after = [x for x in b if x["t"] >= end_ts and x["t"] + 300 <= min(e, cutoff).timestamp()]
        trig = None
        for i, x in enumerate(after):
            if plan["side"] == "long" and x["c"] > rng["high"]:
                trig = i
                break
            if plan["side"] == "short" and x["c"] < rng["low"]:
                trig = i
                break
        if trig is None:
            continue
        entry = after[trig]["c"]
        mode = plan.get("stop_mode", "mid")
        if mode.startswith("price") or mode.startswith("atr"):
            mode = "pips:%s" % plan["stop_pips"]
        try:
            p = planmod.make_plan(pair, plan["side"], entry, mode, plan.get("target_mode", "2R")
                                  if plan.get("target_mode", "2R").upper().endswith("R") else "%sR" % plan["reward_risk"],
                                  spread, rng)
        except ValueError:
            continue
        risk = abs(entry - p["stop"])
        res = None
        rest = [x for x in b if x["t"] >= after[trig]["t"] + 300 and x["t"] + 300 <= cutoff.timestamp()]
        for x in rest:
            if plan["side"] == "long":
                if x["l"] <= p["stop"]:
                    res = -1.0
                    break
                if x["h"] >= p["target"]:
                    res = p["reward_risk"]
                    break
            else:
                if x["h"] >= p["stop"]:
                    res = -1.0
                    break
                if x["l"] <= p["target"]:
                    res = p["reward_risk"]
                    break
        if res is None:
            last = rest[-1]["c"] if rest else entry
            res = ((last - entry) if plan["side"] == "long" else (entry - last)) / risk
            outcome = "flat-by"
        else:
            outcome = "target" if res > 0 else "stop"
        out.append({"date": d.isoformat(), "entry": fx.rnd(pair, entry), "outcome": outcome, "r": round(res, 2)})
    return out


def verdict(mc, hist):
    edge = mc["avg_r"]
    n = len(hist)
    havg = (sum(h["r"] for h in hist) / n) if n else None
    if n >= 10 and havg is not None and havg > 0.15 and edge > 0:
        return "Positive on both views: the setup has worked on this pair lately. Still a probability, not a promise."
    if n >= 10 and havg is not None and havg < -0.1:
        return "History says this setup LOST on this pair lately (avg %.2fR over %d trades). Skip it or change the rule." % (havg, n)
    if abs(edge) < 0.1:
        return "About a coin flip after costs. Nothing here says you have an edge."
    if n < 10:
        return "Too few past setups (%d) to trust the history; the simulation alone says avg %.2fR." % (n, edge)
    return "Mixed: simulation avg %.2fR, history avg %.2fR over %d trades. Size small or skip." % (edge, havg, n)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--sims", type=int, default=10000)
    r.add_argument("--seed", type=int, default=19)
    r.add_argument("--until")
    r.add_argument("--minutes", type=int, default=30)
    r.add_argument("--source", choices=["yahoo", "mt5"])
    r.add_argument("--write", action="store_true")
    r.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    plan = fx.load_json(fx.path("plan.json"))
    if not plan:
        print("No fx/plan.json. Run /fx-plan first.")
        return 2
    pair = plan["pair"]
    try:
        b = fx.bars(pair, "5m", args.source or cfg["data_source"], cfg)
    except fx.DataError as e:
        print("Data error: %s" % e)
        return 2
    until = args.until or plan.get("flat_by") or cfg["flat_by"]
    created = datetime.fromisoformat(plan["created"]) if plan.get("created") else fx.now_utc()
    uh, um = (int(v) for v in until.split(":"))
    t = fx.ny(created)
    end = t.replace(hour=uh, minute=um, second=0, microsecond=0)
    if end <= t:
        end = t + timedelta(hours=4)
    nbars = max(1, int((end - t).total_seconds() // 300))
    session = (plan.get("range") or {}).get("session") or "london"
    # use only bars from the same session hours for the moves (volatility differs by session)
    s_hours = set()
    for x in b:
        s, e = fx.session_window(session, fx.utc_from_ts(x["t"]))
        if s and s.timestamp() <= x["t"] < e.timestamp():
            s_hours.add(x["t"])
    moves = bar_moves([x for x in b if x["t"] in s_hours]) or bar_moves(b)
    mc = simulate(moves, plan["entry"], plan["stop"], plan["target"], plan["side"], nbars, args.sims, args.seed)
    hist = history(pair, b, plan, session, args.minutes, until, float(plan.get("spread_pips") or 1.0))
    v = verdict(mc, hist)
    result = {"pair": pair, "plan": {k: plan[k] for k in ("side", "entry", "stop", "target", "reward_risk")},
              "bars_ahead": nbars, "monte_carlo": mc, "history": hist, "verdict": v,
              "data_days": len({fx.ny(fx.utc_from_ts(x["t"])).date() for x in b})}
    if args.write:
        fx.save_json(fx.path("replay.json"), result)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print("TIME MACHINE  %s %s entry %s stop %s target %s (%sR), until %s NY (%d bars)" % (
        plan["side"].upper(), pair, plan["entry"], plan["stop"], plan["target"], plan["reward_risk"], until, nbars))
    print("Monte Carlo, %d sessions from %d real %s-session 5m bars (%d days):" % (
        mc["sims"], len(moves), session, result["data_days"]))
    print("  target first %5.1f%%   stop first %5.1f%%   neither by %s %5.1f%% (avg %.2fR there)" % (
        mc["target_first"] * 100, mc["stop_first"] * 100, until, mc["neither"] * 100, mc["neither_avg_r"]))
    print("  average R per trade: %+.2f" % mc["avg_r"])
    if hist:
        w = sum(1 for h in hist if h["outcome"] == "target")
        l_ = sum(1 for h in hist if h["outcome"] == "stop")
        f = len(hist) - w - l_
        print("History, same rule on past %s sessions: %d setups, %d target, %d stop, %d flat-by, avg %+.2fR" % (
            session, len(hist), w, l_, f, sum(h["r"] for h in hist) / len(hist)))
        for h in hist[-8:]:
            print("    %s entry %s -> %-7s %+.2fR" % (h["date"], h["entry"], h["outcome"], h["r"]))
    else:
        print("History: the rule never fired in the data.")
    print("VERDICT: " + v)
    print("Spread and slippage are not in the simulation. Past bars do not promise future ones. Next: /fx-size.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

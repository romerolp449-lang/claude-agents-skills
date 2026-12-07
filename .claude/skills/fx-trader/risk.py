"""fx risk manager: every order against your limits, before it can reach MT5.

  python risk.py check [--balance 1000] [--from-mt5] [--source yahoo|mt5] [--now ...]
  python risk.py today                    risk used today, trades today

Checks each order in fx/orders.json and prints PASS or BLOCK with every reason.
For a new position: allowed pair, valid side, lots within min / max / step,
stop-loss and take-profit present and on the right sides, loss at the stop
(from the worse of the plan's entry and a fresh price) within your max loss
per trade, reward:risk at least your minimum, the day's realised loss plus open
risk plus this trade within the daily loss limit, trades per day, margin, the
spread right now, the market open and inside your entry sessions, before
flat_by, away from the 17:00 NY rollover and the Friday close, no high-impact
news for either currency within avoid_news_minutes, no position already open
on the pair. Closing a position (intent "close") is never blocked by a daily
limit. Verdicts go to fx/state/risk.json; /fx-broker only sends a PASS from
today with the same fingerprint.
"""

import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402
import news  # noqa: E402


def day_stats(log, day):
    realized = 0.0
    open_risk = 0.0
    trades = 0
    open_pairs = set()
    open_fp = {}
    for e in log:
        if e.get("event") == "placed" and e.get("intent", "open") == "open":
            if e.get("day") == day:
                trades += 1
            open_fp[e.get("position") or e["fingerprint"]] = e
        if e.get("event") == "closed":
            if e.get("day") == day:
                realized += float(e.get("profit") or 0.0)
            open_fp.pop(e.get("position") or e.get("fingerprint"), None)
    for e in open_fp.values():
        open_risk += float(e.get("max_loss") or 0.0)
        open_pairs.add(e["pair"])
    return {"realized": round(realized, 2), "open_risk": round(open_risk, 2), "trades": trades,
            "open_pairs": sorted(open_pairs)}


def check_order(o, cfg, ctx):
    """ctx: now, balance, quote, pip_value, margin_per_lot, stats, events. Returns list of reasons."""
    r = []
    pair = o.get("pair", "")
    try:
        fx.norm_pair(pair)
    except ValueError:
        return ["not a valid pair: %r" % pair]
    if o.get("side") not in ("buy", "sell"):
        r.append("side must be buy or sell")
    lots = float(o.get("lots") or 0)
    step = float(cfg["lot_step"])
    if lots < float(cfg["min_lot"]):
        r.append("lots %.2f under the minimum %.2f" % (lots, cfg["min_lot"]))
    if abs(round(lots / step) * step - lots) > 1e-9:
        r.append("lots %.3f is not a multiple of %.2f" % (lots, step))
    if o.get("intent") == "close":
        return r
    if pair in cfg.get("blocked_pairs", []):
        r.append("%s is on your blocked list" % pair)
    allowed = set(cfg.get("pairs", [])) | set(fx.PAIRS if cfg.get("allow_all_pairs") else [])
    if pair not in allowed:
        r.append("%s is not in your pairs list (fx/config.json)" % pair)
    if lots > float(cfg["max_lots"]):
        r.append("lots %.2f over max_lots %.2f" % (lots, cfg["max_lots"]))
    sl, tp = o.get("sl"), o.get("tp")
    if not sl:
        r.append("no stop-loss: every trade needs one")
    if not tp:
        r.append("no take-profit")
    if r:
        return r
    q = ctx["quote"]
    pip = fx.pip_size(pair)
    if o["side"] == "buy":
        entry = max(float(o["entry_ref"]), q["ask"])
        risk_pips = (entry - sl) / pip
        reward_pips = (tp - entry) / pip
        if sl >= q["bid"]:
            r.append("stop %s is at or above the bid %s" % (sl, fx.rnd(pair, q["bid"])))
        if tp <= q["ask"]:
            r.append("target %s is at or below the ask %s" % (tp, fx.rnd(pair, q["ask"])))
    else:
        entry = min(float(o["entry_ref"]), q["bid"])
        risk_pips = (sl - entry) / pip
        reward_pips = (entry - tp) / pip
        if sl <= q["ask"]:
            r.append("stop %s is at or below the ask %s" % (sl, fx.rnd(pair, q["ask"])))
        if tp >= q["bid"]:
            r.append("target %s is at or above the bid %s" % (tp, fx.rnd(pair, q["bid"])))
    if risk_pips <= 0 or reward_pips <= 0:
        r.append("price has already moved past the stop or the target")
        return r
    loss = risk_pips * ctx["pip_value"] * lots
    cap = ctx["balance"] * float(cfg["risk_per_trade_pct"]) / 100.0
    if cfg.get("max_loss_per_trade"):
        cap = min(cap, float(cfg["max_loss_per_trade"]))
    ctx["loss"] = loss
    if loss > cap * 1.02:
        r.append("loss at the stop %.2f (%.1f pips from %s) is over your max %.2f" % (
            loss, risk_pips, fx.rnd(pair, entry), cap))
    rr = reward_pips / risk_pips
    if rr < float(cfg["min_reward_risk"]) - 1e-6:
        r.append("reward:risk %.2f is under your minimum %.2f" % (rr, cfg["min_reward_risk"]))
    st = ctx["stats"]
    day_cap = ctx["balance"] * float(cfg["daily_loss_limit_pct"]) / 100.0
    used = max(0.0, -st["realized"]) + st["open_risk"]
    if used + loss > day_cap:
        r.append("daily loss limit: %.2f lost/at risk today + %.2f > %.2f" % (used, loss, day_cap))
    if cfg.get("max_trades_per_day") and st["trades"] >= int(cfg["max_trades_per_day"]):
        r.append("already %d trades today (max %d)" % (st["trades"], cfg["max_trades_per_day"]))
    if pair in st["open_pairs"]:
        r.append("a position on %s is already open" % pair)
    margin = lots * ctx["margin_per_lot"]
    if margin > ctx["balance"] * float(cfg["max_margin_pct"]) / 100.0:
        r.append("margin %.2f over %s%% of balance" % (margin, cfg["max_margin_pct"]))
    if q["spread_pips"] > fx.max_spread(cfg, pair):
        r.append("spread %.1f pips is over your max %.1f" % (q["spread_pips"], fx.max_spread(cfg, pair)))
    if fx.is_metal(pair) and q.get("source", "mt5") != "mt5":
        r.append("%s needs MT5 spot prices to check an order (Yahoo only has futures): use --source mt5" % pair)
    now = ctx["now"]
    if not fx.instrument_open(pair, now):
        r.append("market is closed for %s%s" % (pair, " (metals pause 17:00-18:00 NY)" if fx.market_open(now) else ""))
    else:
        act = fx.active_sessions(now)
        if not set(act) & set(cfg["entry_sessions"]):
            r.append("outside your entry sessions %s (now: %s)" % (cfg["entry_sessions"], ", ".join(act) or "none"))
        if fx.near_rollover(now):
            r.append("too close to the 17:00 NY rollover (wide spreads)")
        if fx.minutes_to_week_close(now) < 60:
            r.append("less than an hour to the Friday close")
        fh, fm = (int(v) for v in cfg["flat_by"].split(":"))
        t = fx.ny(now)
        if (t.hour, t.minute) >= (fh, fm) and t.hour < 17:
            r.append("past your flat-by time %s NY: no new entries" % cfg["flat_by"])
    for e in ctx["events"]:
        r.append("high-impact news: %s %s at %s" % (e["currency"], e["title"], fx.fmt_ny(datetime.fromisoformat(e["time"]))))
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--balance", type=float)
    c.add_argument("--from-mt5", action="store_true")
    c.add_argument("--source", choices=["yahoo", "mt5"])
    c.add_argument("--now")
    t = sub.add_parser("today")
    t.add_argument("--now")
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    now = fx.now_utc(args.now)
    day = fx.trading_day(now)
    log = (fx.load_json(fx.path("state", "broker.json"), {}) or {}).get("log", [])
    st = day_stats(log, day)
    if args.cmd == "today":
        print("Trading day %s: realised P/L %.2f, open risk %.2f, %d trades, open: %s" % (
            day, st["realized"], st["open_risk"], st["trades"], ", ".join(st["open_pairs"]) or "none"))
        return 0
    orders = fx.load_json(fx.path("orders.json"), []) or []
    if not orders:
        print("No orders in fx/orders.json. Run /fx-size first.")
        return 2
    source = args.source or cfg["data_source"]
    balance = args.balance
    if args.from_mt5:
        acc = fx.mt5_connect(cfg).account_info()
        balance = acc.balance
        cfg["account_currency"] = acc.currency
        cfg["leverage"] = acc.leverage
    balance = float(balance or cfg["balance"])
    print("Account currency %s, balance %.2f. Amounts below are in %s." % (fx.acct(cfg), balance, fx.acct(cfg)))
    cal = fx.load_json(fx.path("state", "calendar.json"), {}) or {}
    events = cal.get("events", [])
    verdicts = fx.load_json(fx.path("state", "risk.json"), {}) or {}
    if verdicts.get("day") != day:
        verdicts = {"day": day, "verdicts": []}
    any_block = False
    for i, o in enumerate(orders, 1):
        try:
            q = fx.quote(o["pair"], source, cfg)
            pv = fx.pip_value(o["pair"], q["mid"], source, cfg)
            mpl = fx.margin_per_lot(o["pair"], q["mid"], source, cfg)
        except (fx.DataError, ValueError) as e:
            reasons = ["no fresh price: %s" % e]
            q = None
        else:
            near = news.events_near(events, o["pair"], now, int(cfg["avoid_news_minutes"]), cfg["news_impact"])
            ctx = {"now": now, "balance": balance, "quote": q, "pip_value": pv, "margin_per_lot": mpl,
                   "stats": st, "events": near if o.get("intent") != "close" else []}
            reasons = check_order(o, cfg, ctx)
        verdict = "BLOCK" if reasons else "PASS"
        any_block |= bool(reasons)
        print("ORDER %d: %s %.2f %s SL %s TP %s  ->  %s" % (
            i, o.get("side", "?").upper(), float(o.get("lots") or 0), o.get("pair"), o.get("sl"), o.get("tp"), verdict))
        if q:
            print("  fresh %s bid %s ask %s spread %.1f pips (%s)" % (
                o["pair"], fx.rnd(o["pair"], q["bid"]), fx.rnd(o["pair"], q["ask"]), q["spread_pips"], q["source"]))
        for rs in reasons:
            print("  - " + rs)
        verdicts["verdicts"].append({"fingerprint": o.get("fingerprint"), "verdict": verdict, "reasons": reasons,
                                     "time": now.isoformat()})
    if not events:
        print("Note: no economic calendar saved; run /fx-news calendar so news can be checked.")
    print("Today so far: realised %.2f, open risk %.2f, %d trades." % (st["realized"], st["open_risk"], st["trades"]))
    fx.save_json(fx.path("state", "risk.json"), verdicts)
    print("A PASS is a rules check, not a recommendation. Next: /fx-broker." if not any_block else
          "Fix the plan or the size and check again. Nothing blocked reaches the broker.")
    return 1 if any_block else 0


if __name__ == "__main__":
    sys.exit(main())

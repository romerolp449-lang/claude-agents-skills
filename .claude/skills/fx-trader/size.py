"""fx position sizer: lots from your balance and your max loss per trade.

  python size.py order [--balance 1000] [--from-mt5] [--price 1.0850] [--now ...]
  python size.py rules                       show the limits from fx/config.json

Reads fx/plan.json (pair, side, entry, stop, target). Risk per trade is
risk_per_trade_pct of the balance (or max_loss_per_trade if smaller). The loss
at the stop counts the spread too: (stop pips + spread pips) x pip value x lots.
Lots are rounded DOWN to lot_step and checked against min_lot, max_lots and
margin (lots x contract x price / leverage) under max_margin_pct of balance.
A stop too wide for the minimum lot is a refusal, not a smaller order.
Writes ONE order to fx/orders.json with the exact MetaTrader 5 order_send
request. Nothing is placed.
"""

import argparse
import hashlib
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402


def fingerprint(o):
    key = "%s|%s|%s|%s|%s" % (o["pair"], o["side"], o["lots"], o["sl"], o["tp"])
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def compute(cfg, plan, balance, price, pip_value, margin_per_lot):
    pair = plan["pair"]
    spread = float(plan.get("spread_pips") or fx.spread_guess(cfg, pair))
    risk_cap = balance * float(cfg["risk_per_trade_pct"]) / 100.0
    if cfg.get("max_loss_per_trade"):
        risk_cap = min(risk_cap, float(cfg["max_loss_per_trade"]))
    loss_per_lot = (plan["stop_pips"] + spread) * pip_value
    step = float(cfg["lot_step"])
    limits = {
        "max loss per trade": risk_cap / loss_per_lot,
        "max lots": float(cfg["max_lots"]),
        "margin cap": (balance * float(cfg["max_margin_pct"]) / 100.0) / margin_per_lot,
    }
    decided_by = min(limits, key=limits.get)
    lots = math.floor(limits[decided_by] / step + 1e-9) * step
    lots = round(lots, 2)
    res = {"risk_cap": round(risk_cap, 2), "loss_per_lot": round(loss_per_lot, 2), "limits": {
        k: round(v, 3) for k, v in limits.items()}, "decided_by": decided_by, "lots": lots,
        "spread_pips": spread}
    if lots < float(cfg["min_lot"]):
        res["refused"] = ("the stop is %.1f pips (+%.1f spread): even %.2f lots would lose %.2f, over your "
                          "%.2f limit. Use a tighter stop or a bigger risk budget, not a smaller order."
                          % (plan["stop_pips"], spread, cfg["min_lot"], float(cfg["min_lot"]) * loss_per_lot, risk_cap)
                          if decided_by == "max loss per trade" else
                          "%s allows only %.3f lots, under the %.2f minimum." % (decided_by, limits[decided_by], cfg["min_lot"]))
        return res
    res["max_loss"] = round(lots * loss_per_lot, 2)
    res["margin"] = round(lots * margin_per_lot, 2)
    res["reward"] = round(lots * (plan["target_pips"] - spread) * pip_value, 2)
    return res


def build_order(cfg, plan, res, price):
    pair = plan["pair"]
    o = {"pair": pair, "symbol": fx.mt5_symbol(cfg, pair), "side": "buy" if plan["side"] == "long" else "sell",
         "lots": res["lots"], "type": "market", "entry_ref": plan["entry"], "sl": plan["stop"],
         "tp": plan["target"], "max_loss": res["max_loss"], "reward_at_target": res["reward"],
         "margin": res["margin"], "decided_by": res["decided_by"], "intent": "open",
         "why": "%s %s, stop %s pips, target %s pips (%sR)" % (
             plan.get("stop_mode"), plan["side"], plan["stop_pips"], plan["target_pips"], plan["reward_risk"])}
    o["mt5_request"] = {
        "action": "TRADE_ACTION_DEAL", "symbol": o["symbol"], "volume": o["lots"],
        "type": "ORDER_TYPE_BUY" if o["side"] == "buy" else "ORDER_TYPE_SELL",
        "sl": o["sl"], "tp": o["tp"], "deviation": int(cfg["mt5_deviation_points"]),
        "magic": int(cfg["mt5_magic"]), "comment": "fx-skill", "type_time": "ORDER_TIME_GTC",
        "type_filling": "auto"}
    o["fingerprint"] = fingerprint(o)
    return o


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("order")
    o.add_argument("--balance", type=float)
    o.add_argument("--from-mt5", action="store_true", help="read balance from the MT5 account")
    o.add_argument("--price", type=float, help="current price (default: fresh quote)")
    o.add_argument("--source", choices=["yahoo", "mt5"])
    sub.add_parser("rules")
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    if args.cmd == "rules":
        keys = ["account_currency", "leverage", "balance", "demo_only", "risk_per_trade_pct", "max_loss_per_trade",
                "daily_loss_limit_pct", "max_trades_per_day", "min_reward_risk", "max_lots", "max_margin_pct",
                "max_spread_pips", "entry_sessions", "flat_by", "avoid_news_minutes"]
        for k in keys:
            print("  %-22s %s" % (k, json.dumps(cfg.get(k))))
        return 0
    plan = fx.load_json(fx.path("plan.json"))
    if not plan:
        print("No fx/plan.json. Run /fx-plan first.")
        return 2
    source = args.source or cfg["data_source"]
    balance = args.balance
    if args.from_mt5:
        mt5 = fx.mt5_connect(cfg)
        acc = mt5.account_info()
        balance = acc.balance
        cfg["account_currency"] = acc.currency
        cfg["leverage"] = acc.leverage
    balance = float(balance or cfg["balance"])
    cur = fx.acct(cfg)
    pair = plan["pair"]
    try:
        if fx.is_metal(pair) and source != "mt5" and not args.price:
            print("REFUSED: %s orders need MT5 spot prices (Yahoo only has futures). "
                  "Open MT5 and use --source mt5 (or set data_source mt5)." % pair)
            return 1
        q = fx.quote(pair, source, cfg)
        price = args.price or q["mid"]
        if source == "mt5" and q["spread_pips"] > float(plan.get("spread_pips") or 0):
            plan["spread_pips"] = round(q["spread_pips"], 1)   # live spread, not the estimate
        pv = fx.pip_value(pair, price, source, cfg)
        mpl = fx.margin_per_lot(pair, price, source, cfg)
    except fx.DataError as e:
        print("Data error: %s" % e)
        return 2
    res = compute(cfg, plan, balance, price, pv, mpl)
    print("%s %s  balance %.2f %s  leverage 1:%s" % (plan["side"].upper(), pair, balance, cur, cfg["leverage"]))
    print("  pip value %.2f %s per lot, margin %.2f %s per lot at %s" % (pv, cur, mpl, cur, fx.rnd(pair, price)))
    print("  risk budget %.2f %s; loss per lot at the stop %.2f %s (%.1f pips + %.1f spread)" % (
        res["risk_cap"], cur, res["loss_per_lot"], cur, plan["stop_pips"], res["spread_pips"]))
    for k, v in res["limits"].items():
        print("    %-20s allows %.3f lots" % (k, v))
    if res.get("refused"):
        print("REFUSED: " + res["refused"])
        return 1
    order = build_order(cfg, plan, res, price)
    fx.save_json(fx.path("orders.json"), [order])
    print("ORDER: %s %.2f lots %s, SL %s, TP %s" % (order["side"].upper(), order["lots"], pair, order["sl"], order["tp"]))
    print("  max loss about %.2f %s at the stop, about %.2f %s at the target, margin %.2f %s" % (
        order["max_loss"], cur, order["reward_at_target"], cur, order["margin"], cur))
    order["currency"] = cur
    fx.save_json(fx.path("orders.json"), [order])
    print("  decided by: %s" % res["decided_by"])
    print("Wrote %s. Nothing is placed. Next: /fx-risk." % fx.path("orders.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

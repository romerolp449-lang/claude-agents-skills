"""fx broker: sends approved orders to MetaTrader 5. DEMO accounts only by default.

  python broker.py account                         who am I connected to (demo or real?)
  python broker.py show                            every ticket in fx/orders.json, READY or not
  python broker.py approve --index 1 --reply "si"  records the user's yes, word for word
  python broker.py send --index 1                  sends it, only if all four gates hold
  python broker.py positions                       open positions
  python broker.py close --ticket 123456 --reply "si"   closes one position (market)
  python broker.py sync                            records positions closed by SL/TP + their P/L
  python broker.py log

An order reaches MT5 only when ALL of these hold, every time:
  1. /fx-risk gave this exact order (fingerprint) a PASS today;
  2. the user typed an explicit yes for this one order, recorded by `approve`
     less than 15 minutes ago (never "yes to all");
  3. the connected MT5 account is a DEMO account (unless the user sets
     "demo_only": false in fx/config.json themselves);
  4. a fresh MT5 order_check accepts it.
Claude Code's own permission prompt for running `send` is the last click.
Needs the MetaTrader 5 terminal open and logged in, and
python -m pip install MetaTrader5.
"""

import argparse
import os
import re
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402

APPROVAL_MINUTES = 15
YES = re.compile(r"^\s*(yes|y|si|sí|confirm|confirmo|confirmado|adelante|envíala|enviala|dale)\b", re.I)
ALL = re.compile(r"\b(all|todas?|todos|everything|cualquier)\b", re.I)


def log_path():
    return fx.path("state", "broker.json")


def load_log():
    return (fx.load_json(log_path(), {}) or {}).get("log", [])


def append(entry):
    log = load_log()
    log.append(entry)
    fx.save_json(log_path(), {"log": log})


def reply_is_yes(reply, order):
    """Explicit yes for THIS order. Returns (ok, why)."""
    if not reply or not YES.search(reply):
        return False, "not an explicit yes (start with 'si' / 'yes')"
    if ALL.search(reply):
        return False, "a yes covers one order, never all of them"
    pairs = set(re.findall(r"\b([A-Za-z]{6})\b", reply.upper()))
    pairs = {p for p in pairs if p[:3] in fx.CURRENCIES + ["XAU", "XAG"] and p[3:] in fx.CURRENCIES}
    if pairs and pairs != {order["pair"]}:
        return False, "the reply names %s but the order is %s" % (", ".join(sorted(pairs)), order["pair"])
    lots = re.findall(r"\b(\d+\.\d+)\s*(?:lot|lote)", reply.lower())
    if lots and any(abs(float(x) - float(order["lots"])) > 1e-9 for x in lots):
        return False, "the reply says %s lots but the order is %.2f" % (", ".join(lots), order["lots"])
    side_words = {"buy": ["sell", "vende", "venta", "short"], "sell": ["buy", "compra", "long"]}
    if any(w in reply.lower().split() for w in side_words[order["side"]]):
        return False, "the reply names the other side"
    return True, "ok"


def risk_pass(fp, now):
    rv = fx.load_json(fx.path("state", "risk.json"), {}) or {}
    if rv.get("day") != fx.trading_day(now):
        return False
    last = [v for v in rv.get("verdicts", []) if v.get("fingerprint") == fp]
    return bool(last) and last[-1]["verdict"] == "PASS"


def approved(fp, now):
    for e in reversed(load_log()):
        if e.get("fingerprint") == fp and e.get("event") in ("placed", "failed"):
            return False
        if e.get("fingerprint") == fp and e.get("event") == "approved":
            return now - datetime.fromisoformat(e["time"]) <= timedelta(minutes=APPROVAL_MINUTES)
    return False


def ticket_text(i, n, o, status):
    arrow = "BUY" if o["side"] == "buy" else "SELL"
    return "\n".join([
        "ORDER %d of %d, MetaTrader 5" % (i, n),
        "  %s %.2f lots %s, market" % (arrow, o["lots"], o["pair"]),
        "  stop-loss %s   take-profit %s" % (o["sl"], o["tp"]),
        "  max loss about %.2f at the stop (can be worse in a fast market or a gap)" % o.get("max_loss", 0),
        "  why: %s" % o.get("why", "-"),
        "  %s" % status,
    ])


def status_of(o, now):
    if not risk_pass(o.get("fingerprint"), now):
        return "NOT READY: needs a PASS from /fx-risk today"
    if approved(o["fingerprint"], now):
        return "APPROVED: send with `broker.py send --index N`"
    return "READY: fx-risk PASS, waiting for your yes"


def filling_mode(mt5, info):
    fm = int(getattr(info, "filling_mode", 0) or 0)
    if fm & 1:
        return mt5.ORDER_FILLING_FOK
    if fm & 2:
        return mt5.ORDER_FILLING_IOC
    return mt5.ORDER_FILLING_RETURN


def account_or_die(mt5, cfg):
    acc = mt5.account_info()
    if acc is None:
        raise SystemExit("MT5 is open but not logged in: %s" % (mt5.last_error(),))
    demo = acc.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
    if cfg.get("demo_only", True) and not demo:
        raise SystemExit("REFUSED: account %s on %s is NOT a demo account. This skill trades demo only "
                         "(demo_only in fx/config.json)." % (acc.login, acc.server))
    return acc, demo


def cmd_account(cfg):
    mt5 = fx.mt5_connect(cfg)
    acc = mt5.account_info()
    if acc is None:
        print("MT5 terminal found but no account logged in.")
        return 2
    mode = {mt5.ACCOUNT_TRADE_MODE_DEMO: "DEMO", mt5.ACCOUNT_TRADE_MODE_CONTEST: "CONTEST"}.get(acc.trade_mode, "REAL")
    ti = mt5.terminal_info()
    print("Account %s on %s  [%s]" % (acc.login, acc.server, mode))
    print("  %s  balance %.2f  equity %.2f  free margin %.2f  leverage 1:%s" % (
        acc.currency, acc.balance, acc.equity, acc.margin_free, acc.leverage))
    print("  algo trading in terminal: %s; trading allowed on account: %s" % (
        "ON" if ti and ti.trade_allowed else "OFF (press 'Algo Trading' in MT5)", acc.trade_allowed))
    if mode == "REAL" and cfg.get("demo_only", True):
        print("  This skill will REFUSE to send orders here (demo_only).")
    return 0


def execute(o, cfg, now, comment="fx-skill"):
    """The MT5 part, shared by manual `send` and the bot. Demo check, live price, spread,
    stop distance, order_check, order_send, log. Returns (ok, message)."""
    fp = o.get("fingerprint")
    mt5 = fx.mt5_connect(cfg)
    acc, demo = account_or_die(mt5, cfg)
    sym = o["symbol"]
    if not mt5.symbol_select(sym, True):
        return False, "MT5 has no symbol %s" % sym
    info = mt5.symbol_info(sym)
    tick = fx.mt5_tick(mt5, sym)
    if tick is None:
        return False, "no live price for %s from MT5" % sym
    if not fx.instrument_open(o["pair"], now):
        return False, "the market is closed for %s right now" % o["pair"]
    is_buy = o["side"] == "buy"
    price = tick.ask if is_buy else tick.bid
    spread_pips = fx.to_pips(o["pair"], tick.ask - tick.bid)
    if spread_pips > fx.max_spread(cfg, o["pair"]):
        return False, "spread is %.1f pips right now (max %s)" % (spread_pips, fx.max_spread(cfg, o["pair"]))
    stops = (info.trade_stops_level or 0) * info.point
    if is_buy and not (o["sl"] < tick.bid - stops and o["tp"] > tick.ask + stops):
        return False, "price %s has moved past the stop or target (or inside the broker's stop level)" % price
    if not is_buy and not (o["sl"] > tick.ask + stops and o["tp"] < tick.bid - stops):
        return False, "price %s has moved past the stop or target (or inside the broker's stop level)" % price
    req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": sym, "volume": float(o["lots"]),
           "type": mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL, "price": price,
           "sl": float(o["sl"]), "tp": float(o["tp"]), "deviation": int(cfg["mt5_deviation_points"]),
           "magic": int(cfg["mt5_magic"]), "comment": comment, "type_time": mt5.ORDER_TIME_GTC,
           "type_filling": filling_mode(mt5, info)}
    chk = mt5.order_check(req)
    if chk is None or chk.retcode not in (0, mt5.TRADE_RETCODE_DONE):
        note = "order_check %s %s" % (getattr(chk, "retcode", None), getattr(chk, "comment", mt5.last_error()))
        append({"time": now.isoformat(), "day": fx.trading_day(now), "event": "failed", "fingerprint": fp,
                "pair": o["pair"], "note": note})
        return False, note
    res = mt5.order_send(req)
    ok = res is not None and res.retcode == mt5.TRADE_RETCODE_DONE
    entry = {"time": now.isoformat(), "day": fx.trading_day(now), "fingerprint": fp, "pair": o["pair"],
             "side": o["side"], "lots": o["lots"], "sl": o["sl"], "tp": o["tp"], "intent": "open",
             "max_loss": o.get("max_loss"), "account": acc.login, "demo": demo, "by": comment}
    if ok:
        entry.update({"event": "placed", "position": res.order, "price": res.price, "deal": res.deal})
        append(entry)
        return True, "PLACED on %s account %s: %s %.2f %s at %s, ticket %s, SL %s TP %s" % (
            "DEMO" if demo else "REAL", acc.login, o["side"].upper(), o["lots"], o["pair"], res.price, res.order,
            o["sl"], o["tp"])
    entry.update({"event": "failed", "note": "%s %s" % (getattr(res, "retcode", None), getattr(res, "comment", mt5.last_error()))})
    append(entry)
    return False, "order_send failed: %s" % entry["note"]


def close_position(cfg, ticket, comment="fx-skill close"):
    """Market-close one position. Returns (ok, message)."""
    mt5 = fx.mt5_connect(cfg)
    account_or_die(mt5, cfg)
    ps = mt5.positions_get(ticket=int(ticket)) or []
    if not ps:
        return False, "no open position with ticket %s" % ticket
    p = ps[0]
    info = mt5.symbol_info(p.symbol)
    tick = fx.mt5_tick(mt5, p.symbol)
    if tick is None:
        return False, "no live price for %s" % p.symbol
    is_buy = p.type == mt5.POSITION_TYPE_BUY
    req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": p.symbol, "volume": p.volume, "position": p.ticket,
           "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY,
           "price": tick.bid if is_buy else tick.ask, "deviation": int(cfg["mt5_deviation_points"]),
           "magic": int(cfg["mt5_magic"]), "comment": comment, "type_time": mt5.ORDER_TIME_GTC,
           "type_filling": filling_mode(mt5, info)}
    res = mt5.order_send(req)
    if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
        return False, "close failed: %s %s" % (getattr(res, "retcode", None), getattr(res, "comment", mt5.last_error()))
    return True, "CLOSED ticket %s %s at %s (P/L before this fill about %.2f)" % (p.ticket, p.symbol, res.price, p.profit)


def cmd_send(args, cfg, orders, now):
    o = orders[args.index - 1]
    fp = o.get("fingerprint")
    if not risk_pass(fp, now):
        print("REFUSED: no PASS from /fx-risk today for this exact order. Run /fx-risk.")
        return 1
    if not approved(fp, now):
        print("REFUSED: no recorded yes for this order in the last %d minutes. Show the ticket and ask." % APPROVAL_MINUTES)
        return 1
    ok, msg = execute(o, cfg, now)
    if ok:
        print(msg)
        print("Next: /fx-alerts to watch it; `broker.py sync` after it closes.")
        return 0
    print("REFUSED/FAILED: %s. Not retried: a new try needs a new /fx-risk and a new yes." % msg)
    return 1


def cmd_positions(cfg):
    mt5 = fx.mt5_connect(cfg)
    ps = mt5.positions_get() or []
    if not ps:
        print("No open positions.")
    for p in ps:
        side = "BUY" if p.type == mt5.POSITION_TYPE_BUY else "SELL"
        print("  ticket %s  %s %.2f %s  open %s  now %s  SL %s TP %s  P/L %.2f%s" % (
            p.ticket, side, p.volume, p.symbol, p.price_open, p.price_current, p.sl, p.tp, p.profit,
            "  (fx-skill)" if p.magic == int(cfg["mt5_magic"]) else ""))
    return 0


def cmd_close(args, cfg, now):
    ok, why = (YES.search(args.reply or "") is not None and not ALL.search(args.reply or "")), ""
    if not ok:
        print("REFUSED: closing needs an explicit yes for this one position (got %r)." % args.reply)
        return 1
    ok, msg = close_position(cfg, args.ticket)
    print(msg)
    if not ok:
        return 1
    cmd_sync(cfg, now)
    return 0


def cmd_sync(cfg, now, out=print):
    mt5 = fx.mt5_connect(cfg)
    log = load_log()
    open_pos = {e["position"]: e for e in log if e.get("event") == "placed" and e.get("position")}
    for e in log:
        if e.get("event") == "closed":
            open_pos.pop(e.get("position"), None)
    if not open_pos:
        out("Nothing to sync.")
        return 0
    n = 0
    for pos, e in open_pos.items():
        deals = mt5.history_deals_get(position=pos) or []
        outs = [d for d in deals if d.entry in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY)]
        if not outs:
            continue
        profit = sum(d.profit + d.commission + d.swap for d in deals)
        d = outs[-1]
        t = fx.utc_from_ts(d.time - fx.mt5_server_offset(mt5, d.symbol, cfg) * 3600)
        append({"time": t.isoformat(), "day": fx.trading_day(t), "event": "closed", "position": pos,
                "fingerprint": e["fingerprint"], "pair": e["pair"], "price": d.price, "profit": round(profit, 2),
                "reason": {mt5.DEAL_REASON_SL: "stop-loss", mt5.DEAL_REASON_TP: "take-profit"}.get(d.reason, "closed")})
        n += 1
        out("  %s ticket %s closed at %s: P/L %.2f" % (e["pair"], pos, d.price, profit))
    if n or out is print:
        out("Synced %d closed position(s)." % n)
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("account", "show", "positions", "sync", "log"):
        s = sub.add_parser(name)
        s.add_argument("--now")
    a = sub.add_parser("approve")
    a.add_argument("--index", type=int, required=True)
    a.add_argument("--reply", required=True)
    a.add_argument("--now")
    s = sub.add_parser("send")
    s.add_argument("--index", type=int, required=True)
    s.add_argument("--now")
    c = sub.add_parser("close")
    c.add_argument("--ticket", required=True)
    c.add_argument("--reply", required=True)
    c.add_argument("--now")
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    now = fx.now_utc(args.now)
    try:
        if args.cmd == "account":
            return cmd_account(cfg)
        if args.cmd == "positions":
            return cmd_positions(cfg)
        if args.cmd == "sync":
            cmd_sync(cfg, now)
            return 0
        if args.cmd == "close":
            return cmd_close(args, cfg, now)
    except fx.DataError as e:
        print("MT5: %s" % e)
        return 2
    if args.cmd == "log":
        for e in load_log():
            print("  %s %-8s %s %s %s %s" % (e["time"][:16], e["event"], e.get("pair", ""), e.get("side", ""),
                                            e.get("lots", ""), e.get("profit", e.get("note", ""))))
        return 0
    orders = fx.load_json(fx.path("orders.json"), []) or []
    if not orders:
        print("No orders in fx/orders.json. Run /fx-size and /fx-risk first.")
        return 2
    if args.cmd == "show":
        for i, o in enumerate(orders, 1):
            print(ticket_text(i, len(orders), o, status_of(o, now)))
        return 0
    if not 1 <= args.index <= len(orders):
        print("No order %d." % args.index)
        return 2
    o = orders[args.index - 1]
    if args.cmd == "approve":
        if not risk_pass(o.get("fingerprint"), now):
            print("Not recorded: this order has no PASS from /fx-risk today.")
            return 1
        ok, why = reply_is_yes(args.reply, o)
        if not ok:
            print("Not recorded: %s. Ask again: 'Place this order? Reply si or no.'" % why)
            return 1
        append({"time": now.isoformat(), "day": fx.trading_day(now), "event": "approved",
                "fingerprint": o["fingerprint"], "pair": o["pair"], "side": o["side"], "lots": o["lots"],
                "reply": args.reply})
        print("Recorded your yes for order %d (%s %.2f %s). Valid %d minutes." % (
            args.index, o["side"].upper(), o["lots"], o["pair"], APPROVAL_MINUTES))
        return 0
    try:
        return cmd_send(args, cfg, orders, now)
    except fx.DataError as e:
        print("MT5: %s" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())

"""fx setup: creates fx/config.json and checks the environment.

  python setup.py init [--balance 1000] [--force]   write fx/config.json with safe defaults
  python setup.py check                              python, tzdata, MetaTrader5, MT5 login, data feed
  python setup.py set KEY VALUE                      change one setting (JSON value)
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "check", "set"])
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--balance", type=float)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--from-mt5", action="store_true", help="read currency, leverage, balance and symbol names from MT5")
    args = ap.parse_args(argv)
    p = fx.path("config.json")
    if args.cmd == "init":
        if os.path.isfile(p) and not args.force:
            print("%s already exists (use --force to overwrite)." % p)
            return 1
        cfg = dict(fx.DEFAULT_CONFIG)
        if args.balance:
            cfg["balance"] = args.balance
        if args.from_mt5:
            try:
                mt5 = fx.mt5_connect(cfg)
            except fx.DataError as e:
                print("MT5: %s" % e)
                return 2
            acc = mt5.account_info()
            if acc is None:
                print("MT5 is open but no account is logged in.")
                return 2
            if acc.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
                print("This is NOT a demo account (%s on %s). Log in to a demo account first." % (acc.login, acc.server))
                return 1
            cfg.update({"account_currency": acc.currency, "leverage": acc.leverage, "balance": acc.balance,
                        "data_source": "mt5"})
            syms, suffix = fx.mt5_detect_symbols(mt5, fx.PAIRS + fx.METALS)
            cfg["mt5_symbol_suffix"] = suffix
            cfg["mt5_symbols"] = {k: v for k, v in syms.items() if v != k + suffix}
            missing = [x for x in cfg["pairs"] if x not in syms]
            cfg["pairs"] = [x for x in cfg["pairs"] if x in syms]
            print("MT5 demo %s on %s: %s %.2f, leverage 1:%s" % (acc.login, acc.server, acc.currency, acc.balance, acc.leverage))
            print("Symbols found: %d of %d%s" % (len(syms), len(fx.PAIRS + fx.METALS),
                  ("; broker names: " + ", ".join("%s=%s" % kv for kv in cfg["mt5_symbols"].items())) if cfg["mt5_symbols"] else ""))
            if missing:
                print("Not offered by this broker (removed from your pairs): %s" % ", ".join(missing))
        fx.save_json(p, cfg)
        print("Wrote %s: %s account, 1:%s, risk %s%% per trade, %s%% daily loss limit, demo only, data from %s." % (
            p, cfg["account_currency"], cfg["leverage"], cfg["risk_per_trade_pct"], cfg["daily_loss_limit_pct"],
            cfg["data_source"]))
        return 0
    if args.cmd == "set":
        if len(args.rest) != 2:
            print("usage: setup.py set KEY VALUE")
            return 2
        k, v = args.rest
        cfg = fx.load_json(p, {}) or {}
        try:
            cfg[k] = json.loads(v)
        except ValueError:
            cfg[k] = v
        if k == "demo_only" and cfg[k] is False:
            print("Refused: switching to live trading is a change you make yourself, by editing %s." % p)
            return 1
        fx.save_json(p, cfg)
        print("%s = %s" % (k, json.dumps(cfg[k])))
        return 0
    ok = True
    print("python %s" % sys.version.split()[0])
    print("time zones: OK (%s)" % fx.fmt_ny(fx.now_utc()))
    print("config: %s" % (p if os.path.isfile(p) else "missing -> python setup.py init"))
    try:
        q = fx.quote("EURUSD", "yahoo", fx.load_config())
        print("Yahoo data: OK (EURUSD %s)" % fx.rnd("EURUSD", q["mid"]))
    except fx.DataError as e:
        ok = False
        print("Yahoo data: FAILED %s" % e)
    try:
        import MetaTrader5 as mt5
        print("MetaTrader5 package: %s" % mt5.__version__)
        if mt5.initialize():
            acc = mt5.account_info()
            if acc:
                mode = "DEMO" if acc.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO else "REAL"
                print("MT5 terminal: logged in to %s on %s [%s], %s %.2f" % (acc.login, acc.server, mode, acc.currency, acc.balance))
            else:
                print("MT5 terminal: open, but no account logged in")
            mt5.shutdown()
        else:
            print("MT5 terminal: not reachable (%s). Install MT5, open it, log in to a demo account." % (mt5.last_error(),))
    except ImportError:
        print("MetaTrader5 package: missing -> python -m pip install MetaTrader5")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

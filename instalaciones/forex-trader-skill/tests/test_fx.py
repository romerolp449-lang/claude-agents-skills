"""Offline tests for the fx-* skills. Run: python -m unittest discover -s tests"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "fx-trader"))

import fxcore as fx  # noqa: E402
import entry  # noqa: E402
import plan as planmod  # noqa: E402
import size  # noqa: E402
import risk  # noqa: E402
import broker  # noqa: E402
import news  # noqa: E402
import replay  # noqa: E402
import scan  # noqa: E402


def ny_dt(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=fx.NY).astimezone(fx.UTC)


def make_bars(start_utc, closes, spread=0.0002):
    """5-minute bars from a list of closes; each bar's open is the previous close."""
    out = []
    prev = closes[0]
    t = int(start_utc.timestamp())
    for c in closes:
        out.append({"t": t, "o": prev, "h": max(prev, c) + spread / 2, "l": min(prev, c) - spread / 2, "c": c})
        prev = c
        t += 300
    return out


class Pairs(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(fx.norm_pair("eur/usd"), "EURUSD")
        self.assertEqual(fx.norm_pair("EURUSD=X"), "EURUSD")
        with self.assertRaises(ValueError):
            fx.norm_pair("TSLA")

    def test_pip_size(self):
        self.assertEqual(fx.pip_size("EURUSD"), 0.0001)
        self.assertEqual(fx.pip_size("USDJPY"), 0.01)
        self.assertEqual(fx.pip_size("XAUUSD"), 0.1)

    def test_pip_value(self):
        self.assertAlmostEqual(fx.pip_value_usd("EURUSD", 1.08), 10.0)
        self.assertAlmostEqual(fx.pip_value_usd("USDJPY", 160.0), 1000 / 160.0)
        self.assertAlmostEqual(fx.pip_value_usd("USDCHF", 0.8), 12.5)
        # EURGBP: 1 pip = 10 GBP; GBP = 1.30 USD
        self.assertAlmostEqual(fx.pip_value_usd("EURGBP", 0.83, rate=lambda c: 1.30), 13.0)
        # GBPJPY: 1 pip = 1000 JPY; JPY = 1/160 USD
        self.assertAlmostEqual(fx.pip_value_usd("GBPJPY", 208.0, rate=lambda c: 1 / 160.0), 6.25)
        with self.assertRaises(ValueError):
            fx.pip_value_usd("EURGBP", 0.83)

    def test_margin(self):
        r = lambda c: {"EUR": 1.08, "GBP": 1.30}[c]  # noqa: E731
        self.assertAlmostEqual(fx.margin_usd("EURUSD", 1.0, 1.08, 100, r), 1080.0)
        self.assertAlmostEqual(fx.margin_usd("USDJPY", 0.5, 160.0, 100, r), 500.0)
        self.assertAlmostEqual(fx.margin_usd("EURGBP", 1.0, 0.83, 100, r), 1080.0)


class Clock(unittest.TestCase):
    def test_market_hours(self):
        self.assertFalse(fx.market_open(ny_dt("2026-12-05 12:00")))   # Saturday
        self.assertFalse(fx.market_open(ny_dt("2026-12-06 16:59")))   # Sunday before open
        self.assertTrue(fx.market_open(ny_dt("2026-12-06 17:00")))    # Sunday open
        self.assertTrue(fx.market_open(ny_dt("2026-12-04 16:59")))    # Friday
        self.assertFalse(fx.market_open(ny_dt("2026-12-04 17:00")))   # Friday close
        self.assertEqual(fx.next_open(ny_dt("2026-12-05 12:00")), ny_dt("2026-12-06 17:00"))

    def test_sessions_and_dst(self):
        # Winter: London 08:00 = 03:00 NY. Summer (both DST): also 03:00 NY.
        s, _ = fx.session_window("london", ny_dt("2026-12-04 05:00"))
        self.assertEqual(fx.ny(s).strftime("%H:%M"), "03:00")
        s, _ = fx.session_window("london", ny_dt("2026-07-08 05:00"))
        self.assertEqual(fx.ny(s).strftime("%H:%M"), "03:00")
        # The March gap: US on DST (Mar 8), UK not yet (Mar 29) -> London opens 04:00 NY
        s, _ = fx.session_window("london", ny_dt("2026-03-16 06:00"))
        self.assertEqual(fx.ny(s).strftime("%H:%M"), "04:00")
        act = fx.active_sessions(ny_dt("2026-12-03 09:00"))
        self.assertIn("london", act)
        self.assertIn("newyork", act)

    def test_trading_day_and_rollover(self):
        self.assertEqual(fx.trading_day(ny_dt("2026-12-03 16:59")), "2026-12-03")
        self.assertEqual(fx.trading_day(ny_dt("2026-12-03 17:01")), "2026-12-04")
        self.assertEqual(fx.trading_day(ny_dt("2026-12-06 18:00")), "2026-12-07")
        self.assertTrue(fx.near_rollover(ny_dt("2026-12-03 16:55")))
        self.assertFalse(fx.near_rollover(ny_dt("2026-12-03 16:40")))


class Entry(unittest.TestCase):
    def setUp(self):
        start = ny_dt("2026-12-03 03:00")
        rng = [1.0800, 1.0805, 1.0810, 1.0795, 1.0800, 1.0805]          # 03:00-03:30 range
        self.closes = rng + [1.0806, 1.0808, 1.0809, 1.0818, 1.0820]     # 03:30.. breakout at 03:45 bar
        self.bars = make_bars(start, self.closes, spread=0.0)

    def test_long_trigger(self):
        r = entry.evaluate("EURUSD", self.bars, "london", 30, "both", None, ny_dt("2026-12-03 04:00"), "16:50")
        self.assertEqual(r["state"], "triggered")
        self.assertEqual(r["side"], "long")
        self.assertAlmostEqual(r["price"], 1.0818)

    def test_waiting_then_short(self):
        r = entry.evaluate("EURUSD", self.bars[:8], "london", 30, "both", None, ny_dt("2026-12-03 03:40"), "16:50")
        self.assertEqual(r["state"], "waiting")
        start = ny_dt("2026-12-03 03:00")
        b = make_bars(start, [1.0800, 1.0805, 1.0810, 1.0795, 1.0800, 1.0805, 1.0799, 1.0790], spread=0.0)
        r = entry.evaluate("EURUSD", b, "london", 30, "both", None, ny_dt("2026-12-03 03:45"), "16:50")
        self.assertEqual(r["side"], "short")

    def test_closed_and_forming(self):
        self.assertEqual(entry.evaluate("EURUSD", self.bars, "london", 30, "both", None,
                                        ny_dt("2026-12-05 10:00"), "16:50")["state"], "closed")
        self.assertEqual(entry.evaluate("EURUSD", self.bars[:3], "london", 30, "both", None,
                                        ny_dt("2026-12-03 03:15"), "16:50")["state"], "forming")


class Plan(unittest.TestCase):
    rng = {"high": 1.0820, "low": 1.0790, "mid": 1.0805, "session": "london"}

    def test_long_mid_2r(self):
        p = planmod.make_plan("EURUSD", "long", 1.0825, "mid", "2R", 0.8, self.rng)
        self.assertEqual(p["stop"], 1.0805)
        self.assertEqual(p["target"], 1.0865)
        self.assertEqual(p["stop_pips"], 20.0)
        self.assertEqual(p["reward_risk"], 2.0)

    def test_short_range(self):
        p = planmod.make_plan("EURUSD", "short", 1.0785, "range", "2R", 0.8, self.rng)
        self.assertEqual(p["stop"], 1.0820)
        self.assertEqual(p["target"], 1.0715)

    def test_jpy_pips(self):
        p = planmod.make_plan("USDJPY", "long", 160.500, "pips:15", "1.5R", 1.0)
        self.assertEqual(p["stop"], 160.350)
        self.assertAlmostEqual(p["target"], 160.725)

    def test_refusals(self):
        with self.assertRaises(ValueError):
            planmod.make_plan("EURUSD", "long", 1.0825, "price:1.0830", "2R", 0.8)
        with self.assertRaises(ValueError):
            planmod.make_plan("EURUSD", "long", 1.0825, "pips:3", "2R", 0.8)    # under 5 pips
        with self.assertRaises(ValueError):
            planmod.make_plan("GBPJPY", "long", 208.0, "pips:6", "2R", 3.0)     # under 3x spread


class Size(unittest.TestCase):
    cfg = dict(fx.DEFAULT_CONFIG)
    plan = {"pair": "EURUSD", "side": "long", "entry": 1.0825, "stop": 1.0805, "target": 1.0865,
            "stop_pips": 20.0, "target_pips": 40.0, "reward_risk": 2.0, "spread_pips": 1.0, "stop_mode": "mid"}

    def test_risk_bound(self):
        r = size.compute(self.cfg, self.plan, 1000.0, 1.0825, 10.0, 1082.5)
        # $10 budget / (21 pips * $10) = 0.047 -> 0.04 lots
        self.assertEqual(r["lots"], 0.04)
        self.assertEqual(r["decided_by"], "max loss per trade")
        self.assertAlmostEqual(r["max_loss"], 8.4)

    def test_margin_bound(self):
        cfg = dict(self.cfg, risk_per_trade_pct=50)
        r = size.compute(cfg, self.plan, 1000.0, 1.0825, 10.0, 1082.5)
        self.assertEqual(r["decided_by"], "margin cap")
        self.assertEqual(r["lots"], 0.27)

    def test_refuse_wide_stop(self):
        p = dict(self.plan, stop_pips=150.0)
        r = size.compute(self.cfg, p, 1000.0, 1.0825, 10.0, 1082.5)
        self.assertIn("refused", r)

    def test_order_shape(self):
        r = size.compute(self.cfg, self.plan, 1000.0, 1.0825, 10.0, 1082.5)
        o = size.build_order(self.cfg, self.plan, r, 1.0825)
        self.assertEqual(o["mt5_request"]["type"], "ORDER_TYPE_BUY")
        self.assertEqual(o["mt5_request"]["volume"], 0.04)
        self.assertEqual(len(o["fingerprint"]), 12)


class Risk(unittest.TestCase):
    def ctx(self, **kw):
        c = {"now": ny_dt("2026-12-03 04:00"), "balance": 1000.0,
             "quote": {"bid": 1.0824, "ask": 1.0825, "mid": 1.08245, "spread_pips": 1.0},
             "pip_value": 10.0, "margin_per_lot": 1082.5,
             "stats": {"realized": 0.0, "open_risk": 0.0, "trades": 0, "open_pairs": []}, "events": []}
        c.update(kw)
        return c

    order = {"pair": "EURUSD", "side": "buy", "lots": 0.04, "sl": 1.0805, "tp": 1.0865, "entry_ref": 1.0825,
             "intent": "open"}
    cfg = dict(fx.DEFAULT_CONFIG)

    def test_pass(self):
        self.assertEqual(risk.check_order(self.order, self.cfg, self.ctx()), [])

    def test_blocks(self):
        cases = [
            (dict(self.order, sl=None), {}, "stop-loss"),
            (dict(self.order, lots=0.2), {}, "max"),
            (dict(self.order, tp=1.0840), {}, "reward:risk"),
            (self.order, {"stats": {"realized": -25.0, "open_risk": 0.0, "trades": 1, "open_pairs": []}}, "daily loss"),
            (self.order, {"stats": {"realized": 0.0, "open_risk": 0.0, "trades": 3, "open_pairs": []}}, "trades today"),
            (self.order, {"stats": {"realized": 0.0, "open_risk": 8.0, "trades": 1, "open_pairs": ["EURUSD"]}}, "already open"),
            (self.order, {"now": ny_dt("2026-12-05 10:00")}, "closed"),
            (self.order, {"now": ny_dt("2026-12-03 21:00")}, "entry sessions"),
            (self.order, {"quote": {"bid": 1.0820, "ask": 1.0825, "mid": 1.08225, "spread_pips": 5.0}}, "spread"),
            (self.order, {"events": [{"currency": "USD", "title": "Non-Farm Payrolls", "time": ny_dt("2026-12-03 04:10").isoformat()}]}, "news"),
            (dict(self.order, pair="EURNZD"), {}, "not in your pairs"),
        ]
        for o, kw, word in cases:
            reasons = risk.check_order(o, self.cfg, self.ctx(**kw))
            self.assertTrue(any(word in r for r in reasons), "%s -> %s" % (word, reasons))

    def test_close_never_blocked_by_limits(self):
        o = dict(self.order, intent="close", sl=None, tp=None)
        ctx = self.ctx(stats={"realized": -500.0, "open_risk": 0, "trades": 99, "open_pairs": []},
                       now=ny_dt("2026-12-03 21:00"))
        self.assertEqual(risk.check_order(o, self.cfg, ctx), [])

    def test_day_stats(self):
        log = [{"event": "placed", "day": "2026-12-03", "pair": "EURUSD", "fingerprint": "a", "position": 1, "max_loss": 9},
               {"event": "closed", "day": "2026-12-03", "pair": "EURUSD", "fingerprint": "a", "position": 1, "profit": -9},
               {"event": "placed", "day": "2026-12-03", "pair": "GBPUSD", "fingerprint": "b", "position": 2, "max_loss": 7}]
        st = risk.day_stats(log, "2026-12-03")
        self.assertEqual(st, {"realized": -9.0, "open_risk": 7.0, "trades": 2, "open_pairs": ["GBPUSD"]})


class Broker(unittest.TestCase):
    order = {"pair": "EURUSD", "side": "buy", "lots": 0.04, "fingerprint": "abc"}

    def test_yes(self):
        for r in ["si", "Sí", "yes", "si, EURUSD 0.04 lotes", "confirmo"]:
            self.assertTrue(broker.reply_is_yes(r, self.order)[0], r)

    def test_not_yes(self):
        for r in ["", "ok", "sure", "no", "si a todas", "yes to all", "si GBPUSD", "si 0.10 lotes", "si vende"]:
            self.assertFalse(broker.reply_is_yes(r, self.order)[0], r)

    def test_gates(self):
        d = tempfile.mkdtemp()
        old = fx.FX_DIR
        fx.FX_DIR = d
        try:
            now = ny_dt("2026-12-03 04:00")
            self.assertFalse(broker.risk_pass("abc", now))
            fx.save_json(fx.path("state", "risk.json"), {"day": "2026-12-03", "verdicts": [
                {"fingerprint": "abc", "verdict": "PASS"}]})
            self.assertTrue(broker.risk_pass("abc", now))
            self.assertFalse(broker.risk_pass("abc", ny_dt("2026-12-03 18:00")))  # next trading day
            self.assertFalse(broker.approved("abc", now))
            broker.append({"time": now.isoformat(), "event": "approved", "fingerprint": "abc"})
            self.assertTrue(broker.approved("abc", now + timedelta(minutes=10)))
            self.assertFalse(broker.approved("abc", now + timedelta(minutes=20)))   # expired
            broker.append({"time": now.isoformat(), "event": "placed", "fingerprint": "abc"})
            self.assertFalse(broker.approved("abc", now + timedelta(minutes=1)))    # one yes, one order
        finally:
            fx.FX_DIR = old
            shutil.rmtree(d)


class News(unittest.TestCase):
    def test_match(self):
        ps = ["EURUSD", "USDJPY", "AUDUSD"]
        self.assertEqual(news.pairs_for_text("EUR/USD rises as ECB holds", ps)[0], "EURUSD")
        self.assertEqual(news.pairs_for_text("BoJ's Ueda hints at hike", ps), ["USDJPY"])
        self.assertEqual(news.pairs_for_text("Philippines: BSP path in focus", ps), [])

    def test_events_near(self):
        ev = news.parse_events([
            {"title": "CPI", "country": "USD", "date": "2026-12-03T08:30:00-05:00", "impact": "High"},
            {"title": "PMI", "country": "EUR", "date": "2026-12-03T04:00:00-05:00", "impact": "Medium"},
            {"title": "GDP", "country": "NZD", "date": "2026-12-03T08:35:00-05:00", "impact": "High"}])
        near = news.events_near(ev, "EURUSD", ny_dt("2026-12-03 08:10"), 30, ["High"])
        self.assertEqual([e["title"] for e in near], ["CPI"])
        self.assertEqual(news.events_near(ev, "EURUSD", ny_dt("2026-12-03 07:00"), 30, ["High"]), [])


class Replay(unittest.TestCase):
    def test_simulate_bounds(self):
        moves = [(0.001, -0.001, 0.0005), (0.0005, -0.0015, -0.001)]
        r = replay.simulate(moves, 1.0, 0.99, 1.02, "long", 50, 500, 1)
        self.assertAlmostEqual(r["target_first"] + r["stop_first"] + r["neither"], 1.0)

    def test_simulate_certain(self):
        up = [(0.01, 0.0, 0.01)]
        r = replay.simulate(up, 1.0, 0.99, 1.02, "long", 10, 100, 1)
        self.assertEqual(r["target_first"], 1.0)
        r = replay.simulate(up, 1.0, 1.01, 0.98, "short", 10, 100, 1)
        self.assertEqual(r["stop_first"], 1.0)


class Gold(unittest.TestCase):
    def test_contract(self):
        self.assertTrue(fx.is_metal("xau/usd"))
        self.assertEqual(fx.yahoo_symbol("XAUUSD"), "GC=F")
        self.assertAlmostEqual(fx.pip_value_usd("XAUUSD", 3780.0), 10.0)      # 0.1 x 100 oz
        r = lambda c: 1.0  # noqa: E731
        self.assertAlmostEqual(fx.margin_usd("XAUUSD", 0.1, 3780.0, 100, r), 378.0)

    def test_hours(self):
        self.assertFalse(fx.instrument_open("XAUUSD", ny_dt("2026-12-03 17:30")))   # daily break
        self.assertTrue(fx.instrument_open("EURUSD", ny_dt("2026-12-03 17:30")))
        self.assertTrue(fx.instrument_open("XAUUSD", ny_dt("2026-12-03 18:05")))
        self.assertFalse(fx.instrument_open("XAUUSD", ny_dt("2026-12-06 17:30")))   # Sunday opens 18:00

    def test_plan_min_stop(self):
        with self.assertRaises(ValueError):
            planmod.make_plan("XAUUSD", "long", 3780.0, "pips:10", "2R", 3.0)       # $1.00 stop: too tight
        p = planmod.make_plan("XAUUSD", "short", 3780.0, "pips:50", "2R", 3.0)
        self.assertEqual((p["stop"], p["target"]), (3785.0, 3770.0))

    def test_size_and_risk(self):
        cfg = dict(fx.DEFAULT_CONFIG)
        plan = {"pair": "XAUUSD", "side": "long", "entry": 3780.0, "stop": 3775.0, "target": 3790.0,
                "stop_pips": 50.0, "target_pips": 100.0, "reward_risk": 2.0, "spread_pips": 3.0}
        res = size.compute(cfg, plan, 1000.0, 3780.0, 10.0, 3780.0)
        self.assertEqual(res["lots"], 0.01)          # $10 / (53 pips x $10) = 0.0189 -> 0.01
        o = {"pair": "XAUUSD", "side": "buy", "lots": 0.01, "sl": 3775.0, "tp": 3790.0, "entry_ref": 3780.0}
        ctx = {"now": ny_dt("2026-12-03 09:00"), "balance": 1000.0, "pip_value": 10.0, "margin_per_lot": 3780.0,
               "quote": {"bid": 3779.85, "ask": 3780.15, "mid": 3780.0, "spread_pips": 3.0, "source": "mt5"},
               "stats": {"realized": 0.0, "open_risk": 0.0, "trades": 0, "open_pairs": []}, "events": []}
        self.assertEqual(risk.check_order(o, cfg, ctx), [])
        ctx["quote"] = dict(ctx["quote"], source="yahoo GC=F FUTURES, not spot (delayed)")
        self.assertTrue(any("MT5 spot" in x for x in risk.check_order(o, cfg, ctx)))
        ctx["quote"] = dict(ctx["quote"], source="mt5", spread_pips=8.0)
        self.assertTrue(any("spread" in x for x in risk.check_order(o, cfg, ctx)))

    def test_news_words(self):
        self.assertEqual(news.pairs_for_text("Gold rallies as payrolls shrink", ["XAUUSD", "EURGBP"]), ["XAUUSD"])


class Scan(unittest.TestCase):
    def test_daily_breakout_short(self):
        closes = [1.10 + 0.0001 * i for i in range(60)] + [1.09]
        b = [{"t": i, "o": c, "h": c, "l": c, "c": c} for i, c in enumerate(closes)]
        hits, info = scan.daily_setups("EURUSD", b)
        self.assertIn(("breakout20", "short"), [(h[0], h[1]) for h in hits])


if __name__ == "__main__":
    unittest.main()

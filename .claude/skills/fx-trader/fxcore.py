"""fxcore: shared helpers for the fx-* skills.

Pairs, pip sizes, pip values, Forex sessions and market hours, price data
(Yahoo chart JSON by default, MetaTrader 5 when connected), config and state
files. Standard library only, except the optional MetaTrader5 package and
tzdata (pip install tzdata) for time zones on Windows.

Working files live in ./fx/ in the folder Claude runs from:
  fx/config.json        your rules (created with defaults by `fx.py init`)
  fx/watchlist.json     scanner output
  fx/entry.json         entry signal
  fx/plan.json          entry, stop, target
  fx/orders.json        sized order(s), MT5 order_send shape
  fx/state/*.json       risk verdicts, broker log, alerts, news seen
"""

import gzip
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    NY = ZoneInfo("America/New_York")
    LON = ZoneInfo("Europe/London")
    TYO = ZoneInfo("Asia/Tokyo")
    SYD = ZoneInfo("Australia/Sydney")
except Exception:  # pragma: no cover
    sys.exit("Time zones missing. Run: python -m pip install tzdata")

UTC = timezone.utc
FX_DIR = os.environ.get("FX_DIR", "fx")
OFFLINE_DIR = os.environ.get("FX_OFFLINE_DIR")  # tests: read fixtures instead of the network
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fx-trader-skill"

CURRENCIES = ["USD", "EUR", "GBP", "JPY", "CHF", "AUD", "CAD", "NZD"]
# The 28 majors and crosses, in market convention order.
PAIRS = [
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD",
    "EURGBP", "EURJPY", "EURCHF", "EURAUD", "EURCAD", "EURNZD",
    "GBPJPY", "GBPCHF", "GBPAUD", "GBPCAD", "GBPNZD",
    "AUDJPY", "AUDCHF", "AUDCAD", "AUDNZD",
    "CADJPY", "CADCHF", "CHFJPY",
    "NZDJPY", "NZDCHF", "NZDCAD",
]
METALS = ["XAUUSD", "XAGUSD"]
CONTRACT = {"XAUUSD": 100, "XAGUSD": 5000}  # units per 1.0 lot; currencies are 100,000
# Yahoo has no spot gold/silver: the COMEX futures move the same way but sit a few
# dollars away from spot. Good for scanning and replays, never for order levels.
YAHOO_PROXY = {"XAUUSD": "GC=F", "XAGUSD": "SI=F"}
MIN_STOP_PIPS = {"XAUUSD": 20.0, "XAGUSD": 15.0}  # gold: 20 pips = $2.00

DEFAULT_CONFIG = {
    "account_currency": "USD",
    "leverage": 100,
    "balance": 1000.0,
    "demo_only": True,
    "risk_per_trade_pct": 1.0,
    "max_loss_per_trade": None,
    "daily_loss_limit_pct": 3.0,
    "max_trades_per_day": 3,
    "min_reward_risk": 1.5,
    "max_lots": 1.0,
    "lot_step": 0.01,
    "min_lot": 0.01,
    "max_margin_pct": 30.0,
    "max_spread_pips": 3.0,
    "max_spread_pips_metals": 5.0,
    "default_spread_pips": {"default": 1.5, "EURUSD": 0.8, "USDJPY": 1.0, "GBPUSD": 1.2, "XAUUSD": 3.0,
                            "XAGUSD": 3.0},
    "pairs": ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD",
              "EURJPY", "GBPJPY", "EURGBP", "XAUUSD"],
    "blocked_pairs": [],
    "entry_sessions": ["london", "newyork"],
    "flat_by": "16:50",
    "avoid_news_minutes": 30,
    "news_impact": ["High"],
    "data_source": "yahoo",
    "mt5_symbol_suffix": "",
    "mt5_magic": 260519,
    "mt5_deviation_points": 20,
}


# ---------------------------------------------------------------- pairs

def norm_pair(s):
    p = s.upper().replace("/", "").replace("_", "").replace("-", "").replace("=X", "").strip()
    if len(p) != 6:
        raise ValueError("not a currency pair: %r" % s)
    return p


def base_quote(pair):
    p = norm_pair(pair)
    return p[:3], p[3:]


def pip_size(pair):
    p = norm_pair(pair)
    if p == "XAUUSD":
        return 0.1
    if p == "XAGUSD":
        return 0.01
    return 0.01 if p.endswith("JPY") else 0.0001


def digits(pair):
    """Price decimals as most brokers quote them (5-digit / 3-digit)."""
    p = norm_pair(pair)
    if p == "XAUUSD":
        return 2
    if p == "XAGUSD":
        return 3
    return 3 if p.endswith("JPY") else 5


def contract_size(pair):
    return CONTRACT.get(norm_pair(pair), 100000)


def rnd(pair, price):
    return round(price, digits(pair))


def to_pips(pair, distance):
    return distance / pip_size(pair)


def is_metal(pair):
    return norm_pair(pair) in METALS


def yahoo_symbol(pair):
    p = norm_pair(pair)
    return YAHOO_PROXY.get(p, p + "=X")


def min_stop_pips(pair, spread_pips):
    return max(MIN_STOP_PIPS.get(norm_pair(pair), 5.0), 3 * spread_pips)


def max_spread(cfg, pair):
    return float(cfg.get("max_spread_pips_metals", 5.0) if is_metal(pair) else cfg["max_spread_pips"])


def pip_value_usd(pair, price, rate=None):
    """USD value of one pip on 1.0 lot.

    rate(ccy) must return how many USD one unit of ccy is worth; needed only
    when neither side of the pair is USD (a cross)."""
    base, quote = base_quote(pair)
    per_pip_quote = pip_size(pair) * contract_size(pair)  # in quote currency
    if quote == "USD":
        return per_pip_quote
    if base == "USD":
        return per_pip_quote / price
    if rate is None:
        raise ValueError("need a %s->USD rate for cross %s" % (quote, pair))
    return per_pip_quote * rate(quote)


def usd_rate_fetcher(source="yahoo", cfg=None):
    """Returns rate(ccy) -> USD per 1 ccy, from live quotes, cached."""
    cache = {"USD": 1.0}

    def rate(ccy):
        ccy = ccy.upper()
        if ccy in cache:
            return cache[ccy]
        direct = ccy + "USD"
        if direct in PAIRS:
            v = last_price(direct, source, cfg)
        else:
            v = 1.0 / last_price("USD" + ccy, source, cfg)
        cache[ccy] = v
        return v
    return rate


def margin_usd(pair, lots, price, leverage, rate):
    base, _ = base_quote(pair)
    notional_base = lots * contract_size(pair)
    if base == "USD":
        notional_usd = notional_base
    elif pair.endswith("USD"):
        notional_usd = notional_base * price
    else:
        notional_usd = notional_base * rate(base)
    return notional_usd / float(leverage)


# ---------------------------------------------------------------- time & sessions

def now_utc(override=None):
    """override: 'YYYY-MM-DD HH:MM' in New York time (for tests and replays)."""
    if override:
        dt = datetime.strptime(override, "%Y-%m-%d %H:%M").replace(tzinfo=NY)
        return dt.astimezone(UTC)
    return datetime.now(UTC)


def ny(dt):
    return dt.astimezone(NY)


SESSIONS = {
    # name: (tz, open, close) in that city's local time
    "sydney": (SYD, "07:00", "16:00"),
    "tokyo": (TYO, "09:00", "18:00"),
    "london": (LON, "08:00", "17:00"),
    "newyork": (NY, "08:00", "17:00"),
}


def _hm(s):
    h, m = s.split(":")
    return int(h), int(m)


def session_window(name, dt_utc):
    """(start_utc, end_utc) of the session that contains or most recently
    started before dt_utc, on that city's calendar day."""
    tz, o, c = SESSIONS[name]
    local = dt_utc.astimezone(tz)
    for back in range(0, 4):
        d = (local - timedelta(days=back)).date()
        oh, om = _hm(o)
        ch, cm = _hm(c)
        start = datetime(d.year, d.month, d.day, oh, om, tzinfo=tz)
        end = datetime(d.year, d.month, d.day, ch, cm, tzinfo=tz)
        if start.weekday() >= 5:
            continue
        if start <= local:
            return start.astimezone(UTC), end.astimezone(UTC)
    return None, None


def active_sessions(dt_utc):
    out = []
    if not market_open(dt_utc):
        return out
    for name in SESSIONS:
        s, e = session_window(name, dt_utc)
        if s and s <= dt_utc < e:
            out.append(name)
    return out


def market_open(dt_utc):
    """Spot FX trades from Sunday 17:00 to Friday 17:00 New York time."""
    t = ny(dt_utc)
    wd = t.weekday()  # Mon=0 .. Sun=6
    minutes = t.hour * 60 + t.minute
    if wd == 5:
        return False
    if wd == 6:
        return minutes >= 17 * 60
    if wd == 4:
        return minutes < 17 * 60
    return True


def instrument_open(pair, dt_utc):
    """FX hours, plus the metals' daily break 17:00-18:00 New York (and Sunday opens at 18:00)."""
    if not market_open(dt_utc):
        return False
    if is_metal(pair):
        t = ny(dt_utc)
        if t.hour == 17:
            return False
    return True


def next_open(dt_utc):
    t = ny(dt_utc)
    if market_open(dt_utc):
        return None
    days = (6 - t.weekday()) % 7
    d = (t + timedelta(days=days)).date()
    return datetime(d.year, d.month, d.day, 17, 0, tzinfo=NY).astimezone(UTC)


def near_rollover(dt_utc, before=10, after=15):
    """The 17:00 New York rollover: spreads widen, swaps are charged."""
    t = ny(dt_utc)
    m = t.hour * 60 + t.minute
    return 17 * 60 - before <= m < 17 * 60 + after


def minutes_to_week_close(dt_utc):
    t = ny(dt_utc)
    days = (4 - t.weekday()) % 7
    d = (t + timedelta(days=days)).date()
    close = datetime(d.year, d.month, d.day, 17, 0, tzinfo=NY)
    return (close - t).total_seconds() / 60.0


def trading_day(dt_utc):
    """The Forex trading day: it rolls at 17:00 New York (Friday 17:00 belongs to Monday)."""
    d = (ny(dt_utc) + timedelta(hours=7)).date()
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.isoformat()


def fmt_ny(dt_utc):
    return ny(dt_utc).strftime("%a %Y-%m-%d %H:%M NY")


# ---------------------------------------------------------------- files

def path(*parts):
    return os.path.join(FX_DIR, *parts)


def load_json(p, default=None):
    if not os.path.isfile(p):
        return default
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def save_json(p, data):
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, p)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    user = load_json(path("config.json"), {}) or {}
    cfg.update(user)
    return cfg


def spread_guess(cfg, pair):
    t = cfg.get("default_spread_pips") or {}
    return float(t.get(norm_pair(pair), t.get("default", 1.5)))


# ---------------------------------------------------------------- data

class DataError(Exception):
    pass


_last_call = [0.0]


def http_get(url, pause=0.35, tries=3):
    if OFFLINE_DIR:
        raise DataError("offline mode: no network (%s)" % url)
    err = None
    for i in range(tries):
        gap = time.time() - _last_call[0]
        if gap < pause:
            time.sleep(pause - gap)
        _last_call[0] = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw
        except (urllib.error.URLError, OSError) as e:
            err = e
            time.sleep(1.0 + i)
    raise DataError("fetch failed: %s (%s)" % (url, err))


INTERVAL_RANGE = {"1m": "5d", "5m": "60d", "15m": "60d", "30m": "60d", "60m": "730d", "1h": "730d", "1d": "2y"}


def _offline_bars(pair, interval):
    f = os.path.join(OFFLINE_DIR, "%s-%s.json" % (norm_pair(pair), interval))
    if not os.path.isfile(f):
        raise DataError("no fixture %s" % f)
    with open(f, encoding="utf-8") as fh:
        return json.load(fh)


def yahoo_bars(pair, interval="5m", rng=None):
    if OFFLINE_DIR:
        return _offline_bars(pair, interval)
    rng = rng or INTERVAL_RANGE.get(interval, "5d")
    sym = yahoo_symbol(pair)
    last = None
    for host in ("query2", "query1"):
        url = "https://%s.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=%s" % (host, sym, rng, interval)
        try:
            data = json.loads(http_get(url).decode("utf-8"))
            res = data["chart"]["result"][0]
            ts = res.get("timestamp") or []
            q = res["indicators"]["quote"][0]
            bars = []
            for i, t in enumerate(ts):
                o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
                if None in (o, h, l, c):
                    continue
                bars.append({"t": int(t), "o": o, "h": h, "l": l, "c": c})
            if not bars:
                raise DataError("no bars for %s" % pair)
            return bars
        except (DataError, KeyError, IndexError, TypeError, ValueError) as e:
            last = e
    raise DataError("Yahoo: %s %s: %s" % (pair, interval, last))


# --- MetaTrader 5 -------------------------------------------------------

_mt5 = None


def mt5_connect(cfg):
    """Initialise the MetaTrader5 package against the running terminal."""
    global _mt5
    if _mt5 is not None:
        return _mt5
    try:
        import MetaTrader5 as mt5
    except ImportError:
        raise DataError("MetaTrader5 package missing: python -m pip install MetaTrader5")
    kw = {}
    if cfg.get("mt5_path"):
        kw["path"] = cfg["mt5_path"]
    if not mt5.initialize(**kw):
        raise DataError("MT5 not reachable: %s. Open MetaTrader 5 and log in to your demo account." % (mt5.last_error(),))
    _mt5 = mt5
    return mt5


MT5_ALIASES = {"XAUUSD": ["XAUUSD", "GOLD"], "XAGUSD": ["XAGUSD", "SILVER"]}


def mt5_symbol(cfg, pair):
    p = norm_pair(pair)
    m = (cfg.get("mt5_symbols") or {}).get(p)
    if m:
        return m
    return p + (cfg.get("mt5_symbol_suffix") or "")


def mt5_detect_symbols(mt5, pairs):
    """Map our pair names to the broker's (suffixes like EURUSD.m, GOLD for XAUUSD)."""
    names = {s.name for s in (mt5.symbols_get() or [])}
    found, suffix = {}, ""
    if "EURUSD" not in names:
        for n in names:
            if n.startswith("EURUSD") and len(n) <= 10:
                suffix = n[6:]
                break
    for p in pairs:
        for cand in MT5_ALIASES.get(p, [p]):
            for name in (cand + suffix, cand):
                if name in names:
                    found[p] = name
                    break
            if p in found:
                break
    return found, suffix


def mt5_server_offset(mt5, sym, cfg=None):
    """Broker server time minus UTC, in whole hours (MT5 bar times are server time).

    Most Forex brokers (XM, IC Markets, Pepperstone...) run on "New York + 7 h"
    so the daily candle opens at 17:00 NY: UTC+2 in winter, UTC+3 in summer.
    While the market is open and ticks are fresh, the live offset is measured
    and used instead; on weekends the last tick is old, so the rule is used.
    `mt5_server_utc_offset` in fx/config.json overrides both."""
    if cfg and cfg.get("mt5_server_utc_offset") is not None:
        return int(cfg["mt5_server_utc_offset"])
    now = datetime.now(UTC)
    rule = int(round((ny(now).utcoffset().total_seconds() / 3600.0) + 7))
    tick = mt5.symbol_info_tick(sym)
    if tick and tick.time and market_open(now):
        measured = (tick.time - time.time()) / 3600.0
        if abs(measured - rule) < 1.5 or abs(measured) <= 14:
            m = int(round(measured))
            if abs(m - rule) <= 1:
                return m
    return rule


def mt5_tick(mt5, sym, tries=6):
    mt5.symbol_select(sym, True)
    for _ in range(tries):
        t = mt5.symbol_info_tick(sym)
        if t and t.bid:
            return t
        time.sleep(0.5)
    return None


TF = {"1m": "TIMEFRAME_M1", "5m": "TIMEFRAME_M5", "15m": "TIMEFRAME_M15", "30m": "TIMEFRAME_M30",
      "60m": "TIMEFRAME_H1", "1h": "TIMEFRAME_H1", "1d": "TIMEFRAME_D1"}
TF_BARS = {"1m": 7200, "5m": 17280, "15m": 5760, "30m": 2880, "60m": 6000, "1h": 6000, "1d": 520}


def mt5_bars(cfg, pair, interval="5m", count=None):
    mt5 = mt5_connect(cfg)
    sym = mt5_symbol(cfg, pair)
    if not mt5.symbol_select(sym, True):
        raise DataError("MT5 has no symbol %s (set mt5_symbol_suffix?)" % sym)
    rates = mt5.copy_rates_from_pos(sym, getattr(mt5, TF[interval]), 0, count or TF_BARS[interval])
    if rates is None or len(rates) == 0:
        raise DataError("MT5 returned no bars for %s: %s" % (sym, mt5.last_error()))
    off = mt5_server_offset(mt5, sym, cfg) * 3600
    return [{"t": int(r["time"]) - off, "o": float(r["open"]), "h": float(r["high"]),
             "l": float(r["low"]), "c": float(r["close"])} for r in rates]


def bars(pair, interval="5m", source="yahoo", cfg=None):
    if source == "mt5":
        return mt5_bars(cfg or load_config(), pair, interval)
    return yahoo_bars(pair, interval)


def quote(pair, source="yahoo", cfg=None):
    """{'bid','ask','mid','spread_pips','time','source'}"""
    cfg = cfg or load_config()
    if source == "mt5":
        mt5 = mt5_connect(cfg)
        sym = mt5_symbol(cfg, pair)
        t = mt5_tick(mt5, sym)
        if not t:
            raise DataError("MT5 no tick for %s" % sym)
        ts = int(t.time) - mt5_server_offset(mt5, sym, cfg) * 3600
        return {"bid": t.bid, "ask": t.ask, "mid": (t.bid + t.ask) / 2.0,
                "spread_pips": to_pips(pair, t.ask - t.bid), "time": ts, "source": "mt5"}
    b = yahoo_bars(pair, "5m", "1d") if not OFFLINE_DIR else bars(pair, "5m", source, cfg)
    last = b[-1]
    sp = spread_guess(cfg, pair) * pip_size(pair)
    mid = last["c"]
    label = ("yahoo %s FUTURES, not spot (delayed)" % YAHOO_PROXY[norm_pair(pair)]) if is_metal(pair) \
        else "yahoo (delayed, spread estimated)"
    return {"bid": mid - sp / 2, "ask": mid + sp / 2, "mid": mid, "spread_pips": spread_guess(cfg, pair),
            "time": last["t"], "source": label}


def mt5_pip_value(cfg, pair):
    """USD per pip per 1.0 lot from the broker's own contract spec (tick value / tick size)."""
    mt5 = mt5_connect(cfg)
    sym = mt5_symbol(cfg, pair)
    mt5.symbol_select(sym, True)
    info = mt5.symbol_info(sym)
    if info is None or not info.trade_tick_size:
        raise DataError("MT5 has no contract spec for %s" % sym)
    return info.trade_tick_value * pip_size(pair) / info.trade_tick_size


def acct(cfg):
    return (cfg.get("account_currency") or "USD").upper()


def usd_to_account(cfg, amount_usd, rate):
    a = acct(cfg)
    return amount_usd if a == "USD" else amount_usd / rate(a)


def pip_value(pair, price, source, cfg):
    """Value of one pip on 1.0 lot in the ACCOUNT currency. MT5's own figure when
    connected (right for any broker's contract), else computed from live rates."""
    if source == "mt5":
        return mt5_pip_value(cfg, pair)
    rate = usd_rate_fetcher(source, cfg)
    return usd_to_account(cfg, pip_value_usd(pair, price, rate), rate)


def margin_per_lot(pair, price, source, cfg):
    """Margin for 1.0 lot in the account currency: MT5's order_calc_margin when connected."""
    if source == "mt5":
        mt5 = mt5_connect(cfg)
        sym = mt5_symbol(cfg, pair)
        mt5.symbol_select(sym, True)
        m = mt5.order_calc_margin(mt5.ORDER_TYPE_BUY, sym, 1.0, price)
        if m is not None:
            return float(m)
    rate = usd_rate_fetcher(source if source != "mt5" else "yahoo", cfg)
    return usd_to_account(cfg, margin_usd(pair, 1.0, price, cfg["leverage"], rate), rate)


def last_price(pair, source="yahoo", cfg=None):
    return quote(pair, source, cfg)["mid"]


# ---------------------------------------------------------------- indicators

def sma(vals, n):
    if len(vals) < n:
        return None
    return sum(vals[-n:]) / float(n)


def atr(bars_, n=14):
    if len(bars_) < n + 1:
        return None
    trs = []
    for i in range(1, len(bars_)):
        h, l, pc = bars_[i]["h"], bars_[i]["l"], bars_[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-n:]) / float(n)


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    if al == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + ag / al)


def bars_between(bars_, start_utc, end_utc):
    s, e = start_utc.timestamp(), end_utc.timestamp()
    return [b for b in bars_ if s <= b["t"] < e]


def opening_range(bars_, session, dt_utc, minutes=30, interval_sec=300):
    """High/low of the first `minutes` of `session` on the day of dt_utc.
    Returns dict or None when the range is not complete yet."""
    s, _ = session_window(session, dt_utc)
    if s is None:
        return None
    e = s + timedelta(minutes=minutes)
    rb = [b for b in bars_between(bars_, s, e)]
    if not rb or dt_utc < e:
        return None
    hi = max(b["h"] for b in rb)
    lo = min(b["l"] for b in rb)
    return {"session": session, "start": s.isoformat(), "end": e.isoformat(), "high": hi, "low": lo,
            "mid": (hi + lo) / 2.0, "bars": len(rb)}


def utc_from_ts(t):
    return datetime.fromtimestamp(t, UTC)


DISCLAIMER = ("Educational tooling, not financial advice. Forex is leveraged: you can lose more "
              "than you expect. Demo account first.")

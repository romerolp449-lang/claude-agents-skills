"""fx news: the economic calendar and headlines for the pairs you trade.

  python news.py calendar [--pairs EURUSD,GBPJPY] [--impact High,Medium] [--hours 48] [--all]
  python news.py headlines [--pairs EURUSD] [--hours 24]
  python news.py              both, for fx/watchlist.json + fx/plan.json + config pairs

Calendar: the free weekly feed behind Forex Factory's calendar
(nfs.faireconomy.media/ff_calendar_thisweek.json): time, currency, impact,
forecast and previous. Saved to fx/state/calendar.json; /fx-risk uses it to
block new entries within avoid_news_minutes of a high-impact event for
either currency of the pair.
Headlines: the FXStreet and investingLive (ex ForexLive) news feeds, matched
to your pairs by currency (EUR/USD, euro, ECB, Lagarde...), newest first, only
what is new since the last check, tagged (central bank, inflation, jobs...).
"""

import argparse
import hashlib
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402

CAL_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
FEEDS = {
    "FXStreet": "https://www.fxstreet.com/rss/news",
    "investingLive": "https://investinglive.com/feed/news",
}
CCY_WORDS = {
    "USD": ["usd", "dollar", "fed ", "fed's", "fomc", "powell", "payroll", "nfp", "treasury", "us cpi", "us gdp",
            "us pce", "ism", "us retail", "jobless", "us ", "u.s."],
    "EUR": ["eur", "euro", "ecb", "lagarde", "eurozone", "german", "germany", "france", "italy"],
    "GBP": ["gbp", "pound", "sterling", "boe", "bailey", "uk ", "u.k.", "britain", "british"],
    "JPY": ["jpy", "yen", "boj", "ueda", "japan", "japanese", "mof"],
    "CHF": ["chf", "franc", "snb", "swiss", "switzerland"],
    "AUD": ["aud", "aussie", "rba", "australia", "australian"],
    "CAD": ["cad", "loonie", "boc", "canada", "canadian", "oil"],
    "NZD": ["nzd", "kiwi", "rbnz", "new zealand"],
    "XAU": ["gold", "xau"],
    "XAG": ["silver", "xag"],
}

TAGS = [
    ("central bank", ["fed", "fomc", "ecb", "boe", "boj", "rba", "rbnz", "snb", "boc", "powell", "lagarde",
                      "rate cut", "rate hike", "interest rate", "central bank", "ueda", "bailey"]),
    ("inflation", ["cpi", "inflation", "pce", "ppi", "prices"]),
    ("jobs", ["payroll", "nfp", "jobs", "unemployment", "employment", "jobless"]),
    ("growth", ["gdp", "pmi", "retail sales", "recession", "growth"]),
    ("politics", ["election", "tariff", "sanction", "war", "government", "budget", "trade deal"]),
    ("intervention", ["intervention", "intervene", "mof"]),
]


def tag(text):
    t = text.lower()
    return [name for name, words in TAGS if any(w in t for w in words)]


def currencies_for(pairs):
    out = set()
    for p in pairs:
        b, q = fx.base_quote(p)
        out.update([b, q])
    return out


def fetch_calendar():
    if fx.OFFLINE_DIR:
        return fx.load_json(os.path.join(fx.OFFLINE_DIR, "calendar.json"), [])
    import json
    return json.loads(fx.http_get(CAL_URL).decode("utf-8"))


def parse_events(raw):
    ev = []
    for e in raw:
        try:
            t = datetime.fromisoformat(e["date"]).astimezone(fx.UTC)
        except (KeyError, ValueError):
            continue
        ev.append({"time": t.isoformat(), "currency": e.get("country", ""), "impact": e.get("impact", ""),
                   "title": e.get("title", ""), "forecast": e.get("forecast", ""), "previous": e.get("previous", "")})
    ev.sort(key=lambda x: x["time"])
    return ev


def events_near(events, pair, when_utc, minutes, impacts):
    """High-impact events for either currency within +-minutes of when_utc."""
    ccys = currencies_for([pair])
    out = []
    for e in events:
        if e["impact"] not in impacts or e["currency"] not in ccys:
            continue
        t = datetime.fromisoformat(e["time"])
        if abs((t - when_utc).total_seconds()) <= minutes * 60:
            out.append(e)
    return out


def watched_pairs(cfg, args_pairs):
    if args_pairs:
        return [fx.norm_pair(p) for p in args_pairs.split(",")]
    ps = list(cfg["pairs"])
    wl = fx.load_json(fx.path("watchlist.json"), {}) or {}
    ps += [h["pair"] for h in wl.get("hits", [])]
    pl = fx.load_json(fx.path("plan.json"), {}) or {}
    if pl.get("pair"):
        ps.append(pl["pair"])
    seen, out = set(), []
    for p in ps:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def cmd_calendar(args, cfg, now):
    try:
        events = parse_events(fetch_calendar())
    except fx.DataError as e:
        print("Calendar unavailable: %s" % e)
        return 2
    fx.save_json(fx.path("state", "calendar.json"), {"fetched": now.isoformat(), "events": events})
    impacts = [x.strip() for x in (args.impact or ",".join(cfg["news_impact"] + ["Medium"])).split(",")]
    ccys = currencies_for(watched_pairs(cfg, args.pairs)) if not args.all else set(fx.CURRENCIES)
    horizon = now + timedelta(hours=args.hours)
    rows = [e for e in events if e["impact"] in impacts and e["currency"] in ccys
            and now - timedelta(hours=1) <= datetime.fromisoformat(e["time"]) <= horizon]
    print("Economic calendar, next %dh, %s, impact %s" % (args.hours, ",".join(sorted(ccys)), "/".join(impacts)))
    if not rows:
        print("  nothing scheduled.")
    for e in rows:
        t = datetime.fromisoformat(e["time"])
        mark = "!!" if e["impact"] == "High" else "  "
        print("  %s %s  %-3s %-6s %s  (fcst %s, prev %s)" % (
            mark, fx.fmt_ny(t), e["currency"], e["impact"], e["title"], e["forecast"] or "-", e["previous"] or "-"))
    print("Saved %s (%d events this week). /fx-risk blocks entries %d min around High events." % (
        fx.path("state", "calendar.json"), len(events), cfg["avoid_news_minutes"]))
    return 0


def fetch_feed(name):
    if fx.OFFLINE_DIR:
        f = os.path.join(fx.OFFLINE_DIR, "rss-%s.xml" % name)
        with open(f, "rb") as fh:
            return fh.read()
    return fx.http_get(FEEDS[name])


def pairs_for_text(text, pairs):
    """Which of `pairs` a headline is about: a pair named as EUR/USD or EURUSD,
    or a currency word for either side."""
    t = " " + text.lower() + " "
    hit_ccy = {c for c, words in CCY_WORDS.items()
               if any(re.search(r"(?<![a-z])" + re.escape(w.strip()) + r"(?![a-z])", t) for w in words)}
    out = []
    for p in pairs:
        b, q = p[:3], p[3:]
        named = ("%s/%s" % (b, q)).lower() in t or p.lower() in t
        if named or b in hit_ccy or q in hit_ccy:
            out.append((0 if named else 1, p))
    out.sort()
    return [p for _, p in out]


def cmd_headlines(args, cfg, now):
    seen_p = fx.path("state", "news-seen.json")
    seen = set(fx.load_json(seen_p, []) or [])
    since = now - timedelta(hours=args.hours)
    pairs = watched_pairs(cfg, args.pairs)
    items = []
    for name in FEEDS:
        try:
            root = ET.fromstring(fetch_feed(name))
        except (fx.DataError, ET.ParseError, ValueError, OSError) as e:
            print("  %s: no headlines (%s)" % (name, e))
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            try:
                t = parsedate_to_datetime(it.findtext("pubDate")).astimezone(fx.UTC)
            except (TypeError, ValueError):
                continue
            key = hashlib.sha1((title + link).encode()).hexdigest()[:16]
            if t < since or key in seen:
                continue
            about = pairs_for_text(title, pairs)
            if not about:
                continue
            seen.add(key)
            items.append((t, ",".join(about[:3]), title, link, tag(title), name))
    items.sort(key=lambda x: x[0], reverse=True)
    print("Headlines since %s for %s (new only; FXStreet, investingLive)" % (fx.fmt_ny(since), ",".join(pairs)))
    if not items:
        print("  nothing new.")
    for t, p, title, link, tg, src in items[:40]:
        print("  %s  [%s] %s" % (fx.fmt_ny(t), p, title))
        if tg:
            print("      tags: %s" % ", ".join(tg))
        print("      %s" % link)
    fx.save_json(seen_p, sorted(seen)[-3000:])
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="both", choices=["both", "calendar", "headlines"])
    ap.add_argument("--pairs")
    ap.add_argument("--impact")
    ap.add_argument("--hours", type=int, default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--now")
    args = ap.parse_args(argv)
    cfg = fx.load_config()
    now = fx.now_utc(args.now)
    rc = 0
    if args.cmd in ("both", "calendar"):
        a = argparse.Namespace(**vars(args))
        a.hours = args.hours or 48
        rc |= cmd_calendar(a, cfg, now)
    if args.cmd in ("both", "headlines"):
        a = argparse.Namespace(**vars(args))
        a.hours = args.hours or 24
        rc |= cmd_headlines(a, cfg, now)
    return rc


if __name__ == "__main__":
    sys.exit(main())

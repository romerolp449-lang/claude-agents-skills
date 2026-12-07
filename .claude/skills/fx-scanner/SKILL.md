---
name: fx-scanner
description: >-
  Forex Chart Scanner. Scans the 28 major and cross currency pairs, long AND
  short: a daily scan (20-day closing breakout up or down, trend above/below
  the 20 and 50-day averages, RSI oversold / overbought and the bounce back)
  and an intraday opening-range breakout scan on 5-minute bars for the London
  or New York session. Free Yahoo data or MT5 bars. Writes fx/watchlist.json.
  Use when the user says "escanea forex", "scan the pairs", "find me forex
  setups", "qué pares rompen", "London breakout", "opening range forex",
  "which pairs are oversold", "build my forex watchlist", or at the start of
  a Forex session.
---

# fx-scanner

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/scan.py" daily                    # pairs from fx/config.json
python "${CLAUDE_SKILL_DIR}/../fx-trader/scan.py" daily --all              # all 28 pairs
python "${CLAUDE_SKILL_DIR}/../fx-trader/scan.py" daily --pairs EURUSD,GBPJPY
python "${CLAUDE_SKILL_DIR}/../fx-trader/scan.py" orb                      # session now (NY if open, else London)
python "${CLAUDE_SKILL_DIR}/../fx-trader/scan.py" orb --session london --minutes 30
python "${CLAUDE_SKILL_DIR}/../fx-trader/scan.py" orb --now "2026-12-04 05:00"   # replay a past moment (NY time)
```

Add `--source mt5` to use the broker's bars (needs MT5 open, see /fx-trader).

## Steps

1. `alerts.py clock` first: if Forex is closed, the ORB scan shows the last session.
2. Before London (03:00 NY in winter) or before New York (08:00 NY): run `daily`.
3. 30 minutes after the session opens: run `orb`.
4. Show the hits as a short table: pair, setup, side, level. Long and short both count.
5. Opposite signals on one pair (trend short + oversold long) mean "no clear edge": say so.
6. Next: `/fx-news` for the pairs that matter, then `/fx-entry PAIR`.

## Notes

- Session times move with daylight saving in London, New York, Sydney. The
  script works them out (London opens 03:00 NY most of the year, 04:00 NY for
  a few weeks in March and October/November).
- Yahoo has no volume for spot FX, so there are no volume filters.
- XAUUSD (gold) is in the default list. Without MT5 its bars are Yahoo's COMEX futures
  (GC=F): fine for spotting a setup, but the levels are a few dollars off spot. Say so
  when showing a gold hit, and use `--source mt5` before planning a gold trade.
- A scan is a list of charts that match a rule, not a list of trades.

---
name: fx-entry
description: >-
  Forex Entry Timer. Watches a currency pair bar by bar and calls the moment
  to get in: builds the London or New York session opening range (first 30
  minutes by default) from 5-minute bars and triggers on the first completed
  bar that CLOSES above the range high (long) or below the range low (short),
  or through a level you give it. Says closed, forming, waiting (and how many
  pips away), triggered or expired, and writes fx/entry.json for /fx-plan.
  Never places an order. Use when the user says "avísame cuándo entrar",
  "watch EURUSD", "did GBPUSD break the range", "entry signal", "time my
  entry", "rompió el rango", or after /fx-scanner and /fx-news.
---

# fx-entry

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/entry.py" check EURUSD --write
python "${CLAUDE_SKILL_DIR}/../fx-trader/entry.py" check GBPJPY --session london --minutes 30 --side long --write
python "${CLAUDE_SKILL_DIR}/../fx-trader/entry.py" check USDJPY --level 161.20 --side long --write
python "${CLAUDE_SKILL_DIR}/../fx-trader/entry.py" check EURUSD --now "2026-12-04 04:30"   # replay a past moment
```

Exit code 0 = triggered. Add `--source mt5` for the broker's own bars.

## Steps

1. Pick the pair from fx/watchlist.json or the user.
2. Run `check PAIR --write`. Report the state in one line, with the range.
3. Waiting: offer to keep checking every 5 minutes with
   `/loop 5m` on the same command. A loop only watches; it never goes past /fx-plan.
4. Triggered: say the side, the trigger price and the time, then go to `/fx-plan`.
5. Expired (session over or past flat-by): no trade on this pair today.

## Notes

- Only completed bars count: a bar that pokes through and closes back inside is not a breakout.
- Both directions by default; `--side long` or `--side short` to follow the daily trend from /fx-scanner.
- Yahoo bars are a few minutes late. With MT5 connected, prefer `--source mt5`.

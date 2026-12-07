---
name: fx-trader
description: >-
  Forex day-trading pack for MetaTrader 5 (demo account first): the overview,
  first-time setup and the order of the fx-* skills. Creates fx/config.json
  (USD account, 1:100, 1% risk per trade, 3% daily loss limit, demo only),
  checks Python, time zones, the free data feed and the MT5 connection, and
  walks the user through installing MT5 and opening a demo account. Use when
  the user says "forex", "trade forex", "set up forex", "configura forex",
  "conectar MT5", "cuenta demo", "how does the forex pack work", "fx setup",
  or before the first /fx-scanner.
---

# fx-trader

Forex version of the day-trader pack: 28 majors and crosses (plus gold and
silver through MT5), long AND short, Forex sessions instead of the stock
exchange clock, lots and pips instead of shares, MetaTrader 5 instead of
Alpaca. **Demo account only** until the user changes that themselves.

Talk to the user in Spanish unless they write in another language.

All scripts live in this folder. `${CLAUDE_SKILL_DIR}` is this folder; the
other fx-* skills call `${CLAUDE_SKILL_DIR}/../fx-trader/<script>.py`.
Working files go in `fx/` in the current folder.

```bash
python "${CLAUDE_SKILL_DIR}/setup.py" init --balance 1000    # fx/config.json, safe defaults
python "${CLAUDE_SKILL_DIR}/setup.py" check                  # python, tzdata, data feed, MT5 login
python "${CLAUDE_SKILL_DIR}/setup.py" set risk_per_trade_pct 0.5
```

## Gold (XAUUSD) and silver (XAGUSD)

- In the default pairs list. 1 pip = $0.10 of price; on a 100 oz lot that is $10 per pip per lot
  (with MT5 connected the broker's own contract spec is used, whatever its lot size).
- Minimum stop 20 pips ($2.00), max spread 5 pips ($0.50) by default (`max_spread_pips_metals`).
- Daily break 17:00-18:00 New York: no signals or orders then.
- Yahoo has no spot gold, only COMEX futures (GC=F), a few dollars away from spot. Scanner,
  entry heads-ups and replays can use them; plan, size, risk and broker refuse gold without
  MT5 (`--source mt5` or `data_source: "mt5"`), so order levels are always real spot prices.
- Gold news: the headline filter matches "gold"/"XAU"; USD calendar events apply (NFP, CPI, Fed).

## The flow

| step | skill | writes |
| --- | --- | --- |
| 1 | `/fx-alerts clock` is the market open, which sessions | |
| 2 | `/fx-scanner` daily setups or session opening-range breakouts | fx/watchlist.json |
| 3 | `/fx-news` economic calendar + headlines | fx/state/calendar.json |
| 4 | `/fx-entry PAIR` waits for the breakout | fx/entry.json |
| 5 | `/fx-plan` stop and target | fx/plan.json |
| 6 | `/fx-replay` odds: 10,000 simulations + history | fx/replay.json |
| 7 | `/fx-size` lots for your risk | fx/orders.json |
| 8 | `/fx-risk` PASS or BLOCK | fx/state/risk.json |
| 9 | `/fx-broker` your yes, then MT5 demo | fx/state/broker.json |
| 10 | `/fx-alerts` watch stop, target, flat-by | fx/state/alerts.json |

## First-time setup (MetaTrader 5 demo)

1. Requirements: `python -m pip install MetaTrader5 tzdata` (Windows only for MetaTrader5).
2. The user installs MetaTrader 5 from metatrader5.com or their broker's site, and runs the installer themselves.
3. In MT5: File > Open an Account > pick a server (MetaQuotes-Demo, or their broker's demo) > "Open a demo account" > USD, leverage 1:100, any deposit (e.g. 1000).
   The user types the login and password in MT5, never in the chat.
4. In MT5: click **Algo Trading** in the toolbar (it must be green), and in Tools > Options > Expert Advisors allow algorithmic trading.
5. `setup.py check` must say `[DEMO]`. Then `setup.py set data_source "mt5"` to use the broker's own prices and spreads (Yahoo stays the fallback).
6. If the broker names symbols with a suffix (EURUSD.m, EURUSDpro), `setup.py set mt5_symbol_suffix ".m"`.

## The automatic bot (bot.py)

Run from `C:\Users\Leo\forex-trading`. The user switches it on and off; switching it ON is their
authorisation for it to trade by itself on the DEMO account inside fx/config.json limits.

```bash
python "${CLAUDE_SKILL_DIR}/bot.py" status            # ON/OFF, heartbeat, P/L, open trades, last log lines
python "${CLAUDE_SKILL_DIR}/bot.py" log -n 80
python "${CLAUDE_SKILL_DIR}/bot.py" run --once --now "2026-12-04 08:40"   # replay a past moment, never sends
python "${CLAUDE_SKILL_DIR}/bot.py" start --dry-run   # only when the user asks
python "${CLAUDE_SKILL_DIR}/bot.py" stop [--close-all]
```

Start the bot only when the user asks for it in this conversation. Desktop buttons: `Desktop\punto cero\*.bat`.
Strategy: session opening-range breakout, stop at range mid, 2R, history filter (needs >= 10 past
trades of the rule on the pair with a positive average R), all fx-risk checks, flat by 16:50 NY.

## Rules for Claude

- Demo only. `setup.py set demo_only false` is refused on purpose; going live is the user's own edit of fx/config.json, after they have seen it work on demo.
- Never ask for, read back or store an MT5 password or any key.
- No order without /fx-risk PASS + the user's explicit "si" for that one order + Claude Code's permission prompt for `broker.py send`. Never from a /loop or scheduled task.
- Spot FX is open Sunday 17:00 to Friday 17:00 New York. Avoid 16:50-17:15 NY (rollover: wide spreads, swaps) and the last hour of Friday (weekend gaps).
- Educational tooling, not financial advice. Leverage cuts both ways.

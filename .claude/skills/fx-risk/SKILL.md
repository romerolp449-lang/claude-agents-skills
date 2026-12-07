---
name: fx-risk
description: >-
  Forex Risk Manager. Checks every order against your limits before it can
  reach MetaTrader 5, with a fresh price: stop and target present and on the
  right sides, loss at the stop within your max per trade, reward:risk minimum,
  the day's realised loss plus open risk within the daily limit, trades per
  day, one position per pair, margin, the live spread, the market open and
  inside your sessions (London / New York), before flat-by, away from the
  17:00 NY rollover and the Friday close, and no high-impact news for either
  currency within 30 minutes. Prints PASS or BLOCK with every reason and
  records it for /fx-broker. Closing a position is never blocked by a daily
  limit. Use when the user says "revisa la orden", "risk check", "is this
  safe", "can I take this trade", "cuánto he arriesgado hoy", or before
  /fx-broker, always.
---

# fx-risk

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/risk.py" check                    # fx/orders.json vs fx/config.json
python "${CLAUDE_SKILL_DIR}/../fx-trader/risk.py" check --from-mt5 --source mt5
python "${CLAUDE_SKILL_DIR}/../fx-trader/risk.py" today                    # realised P/L, open risk, trades
```

## Steps

1. Run `/fx-news calendar` first if it has not run today, so news can be checked.
2. Run `check` (with MT5 connected: `--from-mt5 --source mt5` for the real balance and spread).
3. PASS: say so in one line and go to `/fx-broker`.
4. BLOCK: list every reason. Never suggest raising a limit to get a PASS;
   suggest fixing the plan, waiting for the news, or skipping the trade.
5. The user can change limits themselves with `setup.py set KEY VALUE`; Claude
   does not change them on its own.

## Notes

- The Forex trading day rolls at 17:00 New York; daily limits reset then.
- A PASS is a rules check, not a recommendation.

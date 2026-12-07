---
name: fx-alerts
description: >-
  Forex Clock and Price Alerts. Says whether spot Forex is open (Sunday 17:00
  to Friday 17:00 New York), which sessions are live (Sydney, Tokyo, London,
  New York, the London/NY overlap), the rollover window and the weekly close,
  with daylight saving handled for each city. Gets quotes (Yahoo delayed, or
  MT5 live bid/ask/spread), and rings once for a price above/below, the plan's
  stop and target, a time like flat-by, or a session opening. Use when the
  user says "está abierto forex", "qué sesión es", "is London open", "precio
  de EURUSD", "avísame si EURUSD llega a", "watch my stop", "recuérdame
  cerrar", or right after /fx-broker places a trade.
---

# fx-alerts

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" clock
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" quote EURUSD GBPJPY USDJPY
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" quote EURUSD --source mt5
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" add --from-plan              # stop, target, flat-by
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" add --pair EURUSD --above 1.0900
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" add --at 16:50 --label "cerrar antes del rollover"
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" add --session london
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" check                         # exit 0 = something rang
python "${CLAUDE_SKILL_DIR}/../fx-trader/alerts.py" list
```

## Steps

1. `clock` answers "is it open / which session" questions directly.
2. After a trade: `add --from-plan`, then offer `/loop 5m` on `check`.
3. When an alert rings, say it in one line. A stop or target alert is
   information: the broker's own SL/TP orders do the closing. For flat-by, go to
   /fx-broker to close (with the user's yes).

## Notes

- Each alert rings once; `reset ID` re-arms it.
- Yahoo quotes are delayed and the spread is estimated; with MT5 open use `--source mt5`.

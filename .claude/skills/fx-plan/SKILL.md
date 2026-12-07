---
name: fx-plan
description: >-
  Forex Exit Planner. Sets the stop-loss and take-profit before you enter,
  long or short. Reads the entry from /fx-entry (or a price you give), puts
  the stop at the opening-range midpoint by default (or the other side of the
  range, an ATR multiple, N pips, or your price), rounds it away from the
  entry, and sets the target at 2R (or any R, or a price). Refuses a stop on
  the wrong side, a target on the wrong side, or a stop too tight to survive
  the spread. Writes fx/plan.json. Use when the user says "dónde pongo el
  stop", "stop loss y take profit", "plan the exit", "what's my R", "risk
  reward", or right after /fx-entry triggers.
---

# fx-plan

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/plan.py" make                          # from fx/entry.json, stop mid, 2R
python "${CLAUDE_SKILL_DIR}/../fx-trader/plan.py" make --stop range --target 1.5R
python "${CLAUDE_SKILL_DIR}/../fx-trader/plan.py" make --stop atr:1.5
python "${CLAUDE_SKILL_DIR}/../fx-trader/plan.py" make --pair EURUSD --side short --entry 1.0830 --stop pips:15 --target 2R
python "${CLAUDE_SKILL_DIR}/../fx-trader/plan.py" make --stop price:1.0795 --target price:1.0900
```

## Steps

1. Run `make` (defaults are fine after a fresh /fx-entry).
2. Show: side, entry, stop (pips), target (pips), reward:risk, flat-by time.
3. REFUSED means the plan is not tradeable as asked; explain the reason in one line
   and offer the nearest valid option (a wider stop, a different target).
4. Next: `/fx-replay` to see the odds, then `/fx-size`.

## Notes

- Stop minimum: 5 pips and 3x the spread. Anything tighter gets hit by noise.
- JPY pairs: 1 pip = 0.01. Others: 0.0001. Gold: 0.1.
- The plan carries `flat_by` (16:50 NY default): day trades close before the rollover.

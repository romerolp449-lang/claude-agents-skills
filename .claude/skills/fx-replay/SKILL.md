---
name: fx-replay
description: >-
  Forex Time Machine. Replays a trade before you risk a dollar: 10,000
  simulated sessions built from the pair's own real 5-minute bars of the last
  60 days (same session hours), from the entry to flat-by, counting target
  first, stop first or neither; plus a backtest of the same opening-range rule
  on every past session in the data. Prints the odds, the average R and a
  plain verdict. Use when the user says "simula el trade", "what are the
  odds", "backtest this", "monte carlo", "replay this trade", "vale la pena",
  or after /fx-plan, before /fx-size.
---

# fx-replay

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/replay.py" run --write
python "${CLAUDE_SKILL_DIR}/../fx-trader/replay.py" run --sims 20000 --seed 7
python "${CLAUDE_SKILL_DIR}/../fx-trader/replay.py" run --until 12:00 --json
```

## Steps

1. Needs fx/plan.json. Run `run --write`.
2. Report: target-first %, stop-first %, neither %, average R, then the history
   line (setups, wins, losses, average R) and the verdict, word for word.
3. A negative history average is a reason to skip; say it plainly.
4. Next: `/fx-size`.

## Notes

- Bars that touch both stop and target count as a loss (conservative).
- Spread, slippage and swaps are not in the simulation.
- 60 days is a small sample; a verdict is a probability, never a promise.

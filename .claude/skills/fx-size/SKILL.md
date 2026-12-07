---
name: fx-size
description: >-
  Forex Position Sizer. Turns the plan into lots: risk per trade as a percent
  of the balance (1% default), the loss at the stop counting the spread, the
  pip value in USD for any pair (direct, inverse or cross, from live rates),
  the margin at your leverage (1:100), rounded DOWN to 0.01 lots, capped by
  max lots and max margin. Says which limit decided it, refuses rather than
  shrinking below the minimum lot, and writes ONE order to fx/orders.json in
  MetaTrader 5's order_send shape. Nothing is placed. Use when the user says
  "cuántos lotes", "tamaño de posición", "lot size", "how much should I
  risk", "arriesgo 1%", "set my rules", or after /fx-plan.
---

# fx-size

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/size.py" order                   # balance from fx/config.json
python "${CLAUDE_SKILL_DIR}/../fx-trader/size.py" order --from-mt5        # balance from the MT5 demo account
python "${CLAUDE_SKILL_DIR}/../fx-trader/size.py" order --balance 2500
python "${CLAUDE_SKILL_DIR}/../fx-trader/size.py" rules                   # show the limits
python "${CLAUDE_SKILL_DIR}/../fx-trader/setup.py" set risk_per_trade_pct 0.5
```

## Steps

1. Needs fx/plan.json. With MT5 connected, use `--from-mt5`.
2. Show: pip value per lot, margin per lot, the three limits, the lots, the
   max loss at the stop and the reward at the target, and "decided by".
3. REFUSED: the stop is too wide for the risk budget even at 0.01 lots. Offer
   a tighter stop (/fx-plan) or a bigger budget; never a smaller-than-minimum order.
4. Next: `/fx-risk`.

## Reference (USD account)

- XXXUSD (EURUSD, GBPUSD, AUDUSD, NZDUSD): $10 per pip per lot.
- USDXXX (USDJPY, USDCHF, USDCAD): 10 units of the quote currency per pip, converted at the price.
- Crosses (EURGBP, GBPJPY...): converted with a live rate.
- XAUUSD: $10 per pip ($0.10) per 100 oz lot; 0.01 lot = $0.10 per pip. Needs MT5 prices.
- 1 lot = 100,000 units; margin at 1:100 = 1% of the notional.
- With `--source mt5` the pip value comes from the broker's contract spec.

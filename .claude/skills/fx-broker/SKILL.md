---
name: fx-broker
description: >-
  Forex Order Executor for MetaTrader 5, DEMO accounts only by default. Shows
  each order as a plain ticket (side, lots, pair, stop-loss, take-profit, max
  loss), records the user's explicit "si" for that one order word for word,
  then sends it to the logged-in MT5 demo account through the official
  MetaTrader5 Python package, only if /fx-risk passed it today and order_check
  accepts it. Also: account info, open positions, closing one position, and
  syncing positions closed by stop or target so the daily loss limit stays
  true. Refuses a real account. Use when the user says "coloca la orden",
  "ejecuta", "compra", "vende", "place the order", "send it to MT5", "cierra
  la posición", "mis posiciones", "conecta MT5", "cuenta demo", or after
  /fx-risk passes.
argument-hint: "[order number]"
---

# fx-broker

The only fx skill that can open a trade. An order reaches MT5 only after ALL of these, every time:

1. **/fx-risk passed this exact order today** (same fingerprint).
2. **The user typed an explicit yes for this one order** ("si", "yes", "confirmo"), recorded by `approve` within 15 minutes.
3. **The MT5 account is a DEMO account** (`demo_only` in fx/config.json, true by default).
4. **MT5's own order_check accepts it**, with a fresh price and spread.
5. **Claude Code asks the user before running `send`** (the command's permission prompt).

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/broker.py" account
python "${CLAUDE_SKILL_DIR}/../fx-trader/broker.py" show
python "${CLAUDE_SKILL_DIR}/../fx-trader/broker.py" approve --index 1 --reply "<user's reply, word for word>"
python "${CLAUDE_SKILL_DIR}/../fx-trader/broker.py" send --index 1
python "${CLAUDE_SKILL_DIR}/../fx-trader/broker.py" positions
python "${CLAUDE_SKILL_DIR}/../fx-trader/broker.py" close --ticket 123456 --reply "<user's reply>"
python "${CLAUDE_SKILL_DIR}/../fx-trader/broker.py" sync
python "${CLAUDE_SKILL_DIR}/../fx-trader/broker.py" log
```

## Steps: opening

1. `account`: confirm `[DEMO]`, Algo Trading ON. If not reachable, send the user to /fx-trader setup.
2. `show`. Only a READY ticket goes to the user. NOT READY goes back to `/fx-risk`.
3. Show ONE ticket and ask: "¿Coloco esta orden en tu cuenta demo? Responde si o no." Never offer "si a todas".
4. `approve --index N --reply "<their reply, exactly>"`. "Not recorded" means it was
   not an explicit yes for this order: ask again. Never turn a reply into a yes yourself.
5. Only after "Recorded your yes": `send --index N`. Report the ticket number and fill price.
6. Then `/fx-alerts add --from-plan`.

## Steps: while open and closing

- `positions` shows P/L. Stop-loss and take-profit sit at the broker, they do not need Claude.
- By flat-by (16:50 NY) anything still open should be closed: show the position, ask for a yes,
  then `close --ticket T --reply "<their reply>"`.
- `sync` after a stop or target fills, so /fx-risk counts the realised loss.

## Never

- Never on a real account; never edits `demo_only`. Going live is the user's own decision and edit.
- Never asks for, reads or repeats an MT5 password.
- Never sends from a /loop, a scheduled task or a background agent: nobody is there to say yes.
- Never retries a failed order without a new /fx-risk and a new yes.
- Never promises a fill price. Educational tooling, not financial advice.

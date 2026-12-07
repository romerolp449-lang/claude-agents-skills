---
name: fx-news
description: >-
  Forex News Monitor. The week's economic calendar (the free feed behind
  Forex Factory: time, currency, impact, forecast, previous) for the
  currencies you trade, flagging high-impact events like Non-Farm Payrolls,
  CPI and central-bank decisions, plus fresh headlines from FXStreet and
  investingLive matched to your pairs and tagged. Saves the calendar so
  /fx-risk blocks new trades around high-impact news. Use when the user says
  "noticias forex", "calendario económico", "is there news today", "when is
  NFP", "any Fed/ECB today", "why is EURUSD moving", "morning briefing",
  or before /fx-entry.
---

# fx-news

```bash
python "${CLAUDE_SKILL_DIR}/../fx-trader/news.py"                          # calendar 48h + headlines 24h
python "${CLAUDE_SKILL_DIR}/../fx-trader/news.py" calendar --hours 72 --impact High
python "${CLAUDE_SKILL_DIR}/../fx-trader/news.py" calendar --all           # every currency
python "${CLAUDE_SKILL_DIR}/../fx-trader/news.py" headlines --pairs EURUSD,USDJPY --hours 12
```

## Steps

1. Run `calendar` at least once a day: it saves `fx/state/calendar.json`,
   which /fx-risk uses to block entries `avoid_news_minutes` (30) before or
   after a High event for either currency of the pair.
2. Show High-impact events (marked `!!`) first, in New York time, with the
   forecast and previous figures.
3. Headlines are only the new ones since the last check. Summarise what
   matters for each pair in one line each; quote titles exactly, with links.
4. If a High event is within the next hour on the pair the user wants:
   say so plainly and suggest waiting until after it.

## Notes

- The calendar feed covers the current week (it rolls on Sunday).
- USD headlines touch every USD pair; that is expected.
- `/loop 30m /fx-news headlines` during a session is fine: it only reads.

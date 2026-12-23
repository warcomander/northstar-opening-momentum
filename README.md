# northstar-opening-momentum

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/warcomander/northstar-opening-momentum/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/warcomander/northstar-opening-momentum/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

Northstar Opening Momentum: a live US-equities paper-trading bot for
predicted.gg, racing five NYSE sessions (Dec 23, 24, 28, 29, 30) under
annualized MPPM (gamma=10) scoring over the five trading-day splits.

Strategy, picked by a rolling 5-day tournament over 127 NYSE sessions
(Jun–Dec 2026 hourly bars, hostile 3 bps/side cost) under the race's own
scoring — median MPPM +0.31, P(MPPM>0) 0.56, vs −0.90 / 0.21 for the
previous race's design and −0.33 / 0.31 for static long:

- Basket: MSFT 30% / META 30% / NVDA 20% / SPY 20%.
- Direction: sign of the basket's first-hour move (09:30–10:30 New
  York); long on a green first hour, short on a red one.
- Exposure 1.6x equity, scaled by the week's locked result: protect a
  lead (x0.3 above +1% cumulative, x0.6 above +0.5%), press when behind
  (1.85x below −0.5%).
- TP-lock: flatten the whole basket at +1.0% on the day and stay flat
  until the next session — MPPM reads split-boundary equity, so a
  banked day beats a heroic one.
- No ordinary stop (stops destroyed the tournament score); a −2.5%
  catastrophic guard keeps ruin out of reach. Flat every night: no
  overnight gap risk across the Christmas closure or the weekend.
- Execution: orders tranched to ≤18% of equity (venue caps one order
  at 25%), positions verified against the venue after entry, missing
  legs retried at half size, persistent state so restarts never
  double-enter, every order tagged `mf1.<commit8>.<n>`.

## Run it

```sh
python3 main.py            # sandbox entrypoint: copies PREDICTED.json to /output
                           # (verbatim bytes; MAKEFUN_BOT_DIR/MAKEFUN_OUTPUT_DIR override)
CT_API_KEY=... RACE_COMMIT8=<commit8> python3 bot.py   # live race bot
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=t8eh7z42&utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>

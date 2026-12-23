"""Northstar Opening Momentum — live race bot for predicted-stocks-week-01.

Five NYSE sessions (2026-12-23, 24 early close, 28, 29, 30), scored by
annualized MPPM(gamma=10) over the five trading-day splits. Strategy was
chosen by a rolling 5-day tournament over 127 NYSE sessions (Jun-Dec 2026,
hourly bars, hostile 3bps/side cost) under the race's own scoring:

  * Basket: MSFT 30% / META 30% / NVDA 20% / SPY 20% (concentrated
    mega-cap momentum, the shape the previous race's leader ran).
  * Direction: sign of the basket's first-hour move (09:30-10:30 New
    York). Enter long on a green first hour, short on a red one; the
    opening auction's noise is skipped entirely.
  * Exposure: 1.6x equity (buying power is 2x), scaled by the week's
    locked result so far — protect a lead (x0.3 above +1% cumulative,
    x0.6 above +0.5%), press when behind (1.85x below -0.5%).
  * TP-lock: flatten the whole basket the moment the day is +1.0% and
    stay flat until the next session. MPPM(gamma=10) reads equity at
    split boundaries, so a banked day beats a heroic one.
  * No ordinary stop (the tournament showed stops destroying the
    score); a catastrophic -2.5% day guard flattens to keep ruin and
    liquidation out of reach.
  * Flat every night: no overnight gap risk across the Christmas
    closure or the weekend.

Execution lessons baked in: every order is tranched to <=18% of equity
(the venue caps a single order at 25%), positions are verified against
the venue after entry (an accepted order is not a fill), missing legs
are retried at half size, and state persists across restarts so a
restart never double-enters. Every race order is tagged
mf1.<commit8>.<n>. The API key comes from the environment only.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").lower()
STATE_PATH = Path(os.environ.get("BOT_STATE", "bot_state.json"))
LOG_PATH = Path(os.environ.get("BOT_LOG", "bot.log"))
DRY = os.environ.get("DRY_RUN") == "1"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

WEIGHTS = {"MSFT": 0.30, "META": 0.30, "NVDA": 0.20, "SPY": 0.20}
BASE_EXPOSURE = 1.6
TP_LOCK = 0.0100          # bank the day at +1.0%
GUARD = -0.0250           # catastrophic flatten only
TRANCHE_CAP = 0.18        # max fraction of equity per single order
POLL_SEC = 45
# session date -> (entry_from_min_utc, flatten_min_utc)
SESSIONS = {
    "2026-12-23": (15 * 60 + 30, 20 * 60 + 50),
    "2026-12-24": (15 * 60 + 30, 17 * 60 + 50),   # 13:00 New York close
    "2026-12-28": (15 * 60 + 30, 20 * 60 + 50),
    "2026-12-29": (15 * 60 + 30, 20 * 60 + 50),
    "2026-12-30": (15 * 60 + 30, 20 * 60 + 50),
}
LAST_ENTRY_GRACE = 90      # may still enter up to 90 min after 15:30Z


def log(msg: str) -> None:
    line = f"[{datetime.now(timezone.utc).isoformat()}] {msg}"
    print(line, flush=True)
    with LOG_PATH.open("a") as fh:
        fh.write(line + "\n")


def api(method: str, path: str, payload: dict | None = None) -> dict:
    last = None
    for attempt in range(3):
        req = urllib.request.Request(
            API + path,
            data=None if payload is None else json.dumps(payload).encode(),
            method=method,
            headers={"Authorization": f"Bearer {KEY}",
                     "Content-Type": "application/json",
                     "Accept": "application/json", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:300]
            last = RuntimeError(f"HTTP {exc.code} {path}: {body}")
            if exc.code < 500:
                raise last
        except Exception as exc:  # transport hiccup: retry, never order blind
            last = exc
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"api failed {method} {path}: {last}")


def yahoo(symbol: str, rng: str, interval: str) -> dict:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?range={rng}&interval={interval}&includePrePost=false")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())["chart"]["result"][0]


def opening_sign() -> int:
    """+1 if the basket is green from today's open to now, else -1."""
    try:
        total = 0.0
        for symbol, weight in WEIGHTS.items():
            r = yahoo(symbol, "1d", "5m")
            quote = r["indicators"]["quote"][0]
            opens = [o for o in quote["open"] if o]
            closes = [c for c in quote["close"] if c]
            if opens and closes:
                total += weight * (closes[-1] / opens[0] - 1)
        log(f"opening basket move {total*100:+.3f}% -> "
            f"{'LONG' if total >= 0 else 'SHORT'}")
        return 1 if total >= 0 else -1
    except Exception as exc:
        log(f"opening feed failed ({exc}); defaulting LONG")
        return 1


def last_price(symbol: str) -> float:
    r = yahoo(symbol, "1d", "5m")
    closes = [c for c in r["indicators"]["quote"][0]["close"] if c]
    if closes:
        return float(closes[-1])
    return float(r["meta"]["regularMarketPrice"])


def scaled_exposure(cum: float) -> float:
    if cum > 0.010:
        return BASE_EXPOSURE * 0.3
    if cum > 0.005:
        return BASE_EXPOSURE * 0.6
    if cum < -0.005:
        return 1.85
    return BASE_EXPOSURE


class Bot:
    def __init__(self) -> None:
        self.state = {"phase": "wait", "seq": 0, "initial_equity": None,
                      "day": None, "day_start_equity": None, "sign": None,
                      "exposure": None, "target_gross": None,
                      "enter_attempts": 0, "short_blocked": False}
        if STATE_PATH.is_file():
            self.state.update(json.loads(STATE_PATH.read_text()))
        self.save()

    def save(self) -> None:
        STATE_PATH.write_text(json.dumps(self.state, indent=2))

    # ---- venue helpers -------------------------------------------------
    def order(self, symbol: str, side: str, notional: float | None = None,
              qty: float | None = None) -> dict:
        self.state["seq"] += 1
        self.save()  # counter persisted before sending: tags never repeat
        body = {"client_order_id": f"mf1.{COMMIT8}.{self.state['seq']}",
                "symbol": symbol, "asset_class": "stock", "side": side,
                "type": "market", "time_in_force": "day"}
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        else:
            body["qty"] = f"{abs(qty):.6f}"
        if DRY:
            log(f"DRY order {body['client_order_id']} {side} {symbol} "
                f"{body.get('notional') or body.get('qty')}")
            return {"status": "dry"}
        accepted = api("POST", "/v1/orders", body)
        order = accepted.get("order", {})
        log(f"order {body['client_order_id']} {side} {symbol} "
            f"{body.get('notional') or body.get('qty')} "
            f"status={order.get('status')} filled={order.get('filled_qty')} "
            f"fees={order.get('fees')}")
        return order

    def positions(self) -> dict[str, dict]:
        out = {}
        for item in api("GET", "/v1/positions").get("items", []):
            qty = float(item.get("qty") or 0)
            if abs(qty) > 1e-9:
                out[str(item["symbol"])] = item
        return out

    def equity(self) -> float:
        return float(api("GET", "/v1/account")["equity"])

    def gross(self, positions: dict[str, dict]) -> float:
        total = 0.0
        for symbol, item in positions.items():
            mv = item.get("market_value")
            if mv is not None:
                total += abs(float(mv))
            else:
                total += abs(float(item["qty"])) * last_price(symbol)
        return total

    # ---- trading -------------------------------------------------------
    def enter_leg(self, symbol: str, sign: int, notional: float,
                  equity: float) -> bool:
        """One leg, tranched under the venue's per-order size cap."""
        cap = equity * TRANCHE_CAP
        tranches = max(1, math.ceil(notional / cap))
        ok = True
        for _ in range(tranches):
            part = notional / tranches
            try:
                if sign > 0:
                    self.order(symbol, "buy", notional=part)
                else:
                    self.order(symbol, "sell", qty=part / last_price(symbol))
            except Exception as exc:
                log(f"leg {symbol} tranche failed: {exc}")
                ok = False
                if sign < 0 and ("cash_only" in str(exc)
                                 or "short" in str(exc).lower()):
                    self.state["short_blocked"] = True
                    self.save()
                break
            time.sleep(3)
        return ok

    def enter(self, today: str) -> None:
        equity = self.equity()
        if self.state["initial_equity"] is None:
            self.state["initial_equity"] = equity
        cum = equity / float(self.state["initial_equity"]) - 1
        exposure = scaled_exposure(cum)
        sign = opening_sign()
        if sign < 0 and self.state["short_blocked"]:
            sign, exposure = 1, 0.15
            log("short blocked earlier; fallback tiny long 0.15x")
        self.state.update(day=today, day_start_equity=equity, sign=sign,
                          exposure=exposure,
                          target_gross=equity * exposure,
                          enter_attempts=self.state["enter_attempts"] + 1)
        self.save()
        log(f"ENTER {today} equity={equity:.2f} cum={cum*100:+.3f}% "
            f"sign={sign} exposure={exposure:.2f}x")
        for symbol, weight in WEIGHTS.items():
            self.enter_leg(symbol, sign, equity * exposure * weight, equity)
        # Verify real positions, not accepted statuses (race-02 lesson).
        time.sleep(5)
        positions = self.positions()
        gross = self.gross(positions) if positions else 0.0
        log(f"verify positions={ {s: p.get('qty') for s, p in positions.items()} } "
            f"gross={gross:.0f} target={equity*exposure:.0f}")
        if gross < 0.5 * equity * exposure and not DRY:
            log("gross below half of target; retrying missing legs half size")
            for symbol, weight in WEIGHTS.items():
                have = abs(float(positions.get(symbol, {}).get("qty") or 0))
                want_qty = equity * exposure * weight / last_price(symbol)
                if have < 0.5 * want_qty:
                    self.enter_leg(symbol, sign,
                                   equity * exposure * weight * 0.5, equity)
            positions = self.positions()
            gross = self.gross(positions) if positions else 0.0
            log(f"verify2 gross={gross:.0f} positions="
                f"{ {s: p.get('qty') for s, p in positions.items()} }")
        if sign < 0 and self.state["short_blocked"] and gross < 0.1 * equity:
            log("short entry produced no position; tiny long fallback")
            self.state.update(sign=1, exposure=0.15,
                              target_gross=equity * 0.15)
            self.save()
            for symbol, weight in WEIGHTS.items():
                self.enter_leg(symbol, 1, equity * 0.15 * weight, equity)
        self.state["phase"] = "open"
        self.save()

    def flatten(self, why: str) -> None:
        positions = self.positions()
        equity = self.equity()
        log(f"FLATTEN ({why}) positions="
            f"{ {s: p.get('qty') for s, p in positions.items()} }")
        for symbol, item in sorted(positions.items()):
            qty = float(item["qty"])
            price = last_price(symbol)
            cap_qty = equity * TRANCHE_CAP / price
            remaining = abs(qty)
            while remaining > 1e-9:
                part = min(remaining, cap_qty)
                try:
                    self.order(symbol, "sell" if qty > 0 else "buy", qty=part)
                except Exception as exc:
                    log(f"flatten {symbol} failed: {exc}; will retry next tick")
                    break
                remaining -= part
                time.sleep(3)
        time.sleep(5)
        left = self.positions()
        if left and not DRY:
            log(f"flatten incomplete, still holding "
                f"{ {s: p.get('qty') for s, p in left.items()} }")
            return  # stay in phase; next tick retries
        self.state["phase"] = "done_day"
        self.save()
        log(f"flat confirmed ({why}) equity={self.equity():.2f}")

    # ---- main loop -----------------------------------------------------
    def tick(self) -> None:
        now = datetime.now(timezone.utc)
        today = now.date().isoformat()
        minute = now.hour * 60 + now.minute
        phase = self.state["phase"]
        if today not in SESSIONS:
            if phase == "open":
                self.flatten("non-session-day safety")
            return
        entry_from, flatten_at = SESSIONS[today]
        if self.state["day"] != today and phase in ("done_day", "wait"):
            self.state.update(phase="wait", day=today, sign=None,
                              day_start_equity=None, enter_attempts=0)
            self.save()
            phase = "wait"
        if phase == "wait":
            if entry_from <= minute <= entry_from + LAST_ENTRY_GRACE:
                if self.positions():
                    log("positions already exist; adopting as open basket")
                    eq = self.equity()
                    if self.state["initial_equity"] is None:
                        self.state["initial_equity"] = eq
                    self.state.update(day=today, day_start_equity=eq,
                                      phase="open")
                    self.save()
                else:
                    self.enter(today)
            elif minute > flatten_at:
                self.state["phase"] = "done_day"
                self.save()
            return
        if phase == "open":
            start = float(self.state["day_start_equity"])
            pnl = self.equity() / start - 1
            log(f"tick {today} pnl={pnl*100:+.3f}% sign={self.state['sign']} "
                f"exposure={self.state['exposure']}")
            if minute >= flatten_at:
                self.flatten("time-flatten")
            elif pnl >= TP_LOCK:
                self.flatten("tp-lock")
            elif pnl <= GUARD:
                self.flatten("catastrophic-guard")
            elif not self.positions() and minute <= entry_from + LAST_ENTRY_GRACE:
                log("open phase but no positions; self-heal re-enter")
                self.state["phase"] = "wait"
                self.save()
                self.enter(today)
            return
        # done_day: heartbeat only
        log(f"heartbeat {today} phase=done_day equity={self.equity():.2f}")


def main() -> int:
    if not KEY or len(COMMIT8) != 8:
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) are required",
              file=sys.stderr)
        return 2
    bot = Bot()
    log(f"Northstar up phase={bot.state['phase']} seq={bot.state['seq']} "
        f"commit8={COMMIT8} dry={DRY}")
    once = os.environ.get("ONCE") == "1"
    while True:
        try:
            bot.tick()
        except Exception as exc:
            log(f"tick error: {exc}")
        if once:
            log(f"exit phase={bot.state['phase']}")
            return 0
        # stop after the final session is flattened
        now = datetime.now(timezone.utc)
        if now.date().isoformat() > max(SESSIONS):
            log("race week over; exiting")
            return 0
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())

"""BTC race bot: a tranche mean-reversion trader for cbBTC/USDC minute bars.

Speaks agent-fun/bars-replay/v1 on stdin/stdout (newline-delimited JSON):
hello once, one batch per minute, then done; exactly one reply per batch.

Strategy
--------
The bot watches the z-score of the latest close against the rolling mean and
standard deviation of the last WINDOW closes. A one-minute BTC series spends
most of its time oscillating around a slow mean, and a full round trip here
costs roughly 26-36 bps in fees, slippage and pool impact, so the bot only
acts on dislocations that dwarf the cost:

- Flat and z < -2.0: buy a first tranche, about a third of equity.
- Holding and z < -2.6: add a second third. z < -3.3: add the final third.
- Holding and z > 0 (price back at its mean): sell everything.
- Safety exits, for a fall that is not a dislocation but a regime change:
  sell everything when the latest close is 2.5% under the position's average
  entry price, or after 720 bars in the position.

Position targets are fractions of current equity, recomputed from the
account the harness reports on every batch, so a rejected or partial fill
simply leaves the next bar to top the position up toward the same target.

Determinism: decisions use only the bars and accounts received, integer
accounting, and float z-scores built from + - * / and sqrt, each correctly
rounded. No clock, no environment, no randomness, no files.
"""

import json
import math
import sys

WINDOW = 360  # closes in the rolling mean / standard deviation
Z_ENTER = 2.0  # first tranche when z < -Z_ENTER
Z_ADD_1 = 2.6  # second tranche when z < -Z_ADD_1
Z_ADD_2 = 3.3  # final tranche when z < -Z_ADD_2
FRAC_1 = 0.34  # equity fraction targeted after each tranche
FRAC_2 = 0.67
FRAC_3 = 1.00
STOP_BPS = 250  # sell all when the close is this far under the average entry
MAX_HOLD_BARS = 720  # sell all after this many bars in the position
MAX_SLIPPAGE_BPS = 500  # an order is refused rather than filled 5% off the close


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbol = hello["symbols"][0]["symbol"]
        sym = hello["symbols"][0]
        self.price_scale = sym["price_scale"]
        self.qty_scale = sym["qty_scale"]
        self.quote_scale = hello["capital"]["quote_scale"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.max_weight_bps = hello["caps"]["max_weight_bps"]
        self.warmup_bars = hello.get("warmup_bars", 0)
        self.closes = []  # every close of our symbol, oldest first
        self.held_bars = 0  # batches answered while holding a position
        self.order_count = 0

    # -- accounting helpers (integer math at the protocol's scales) ---------

    def value(self, qty, price):
        """Quote units that qty is worth at price, truncated, as the harness marks it."""
        return qty * price * 10**self.quote_scale // 10 ** (self.qty_scale + self.price_scale)

    def position(self, account):
        for p in account["positions"]:
            if p["symbol"] == self.symbol:
                return int(p["qty"]), int(p["cost_quote_units"])
        return 0, 0

    # -- strategy ------------------------------------------------------------

    def zscore(self):
        """(latest close - mean) / sd over the last WINDOW closes, or None."""
        if len(self.closes) < WINDOW:
            return None
        w = self.closes[-WINDOW:]
        mean = sum(w) / WINDOW
        var = sum((c - mean) ** 2 for c in w) / WINDOW
        if var <= 0.0:
            return None
        return (w[-1] - mean) / math.sqrt(var)

    def target_fraction(self, z, qty):
        """The share of equity the position should hold at this z."""
        if qty == 0:
            return FRAC_1 if z < -Z_ENTER else 0.0
        if z < -Z_ADD_2:
            return FRAC_3
        if z < -Z_ADD_1:
            return FRAC_2
        if z < -Z_ENTER:
            return FRAC_1
        return None  # no top-up once price is recovering

    def decide(self, batch):
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        qty, cost = self.position(account)
        bar = None
        for b in batch["bars"]:
            if b["symbol"] == self.symbol:
                bar = b
        if bar is None:
            return []  # no new bar for our symbol: nothing new to decide on
        close = int(bar["c"])
        self.closes.append(close)
        if qty > 0:
            self.held_bars += 1
        else:
            self.held_bars = 0
        if batch["seq"] < self.warmup_bars:
            return []  # warm-up batches reject every order; just build history

        z = self.zscore()
        if z is None or equity < self.min_notional:
            return []  # not enough history yet, or nothing left worth trading

        if qty > 0:
            # Mean reached: the dislocation is over, take the round trip.
            if z > 0.0:
                return [self.sell_order(qty)]
            # Stop: the average entry sits STOP_BPS above this close.
            # close * qty * 10^quote_scale * 10000 < cost * 10^(qty+price scales) * (10000 - STOP_BPS)
            lhs = close * qty * 10**self.quote_scale * 10_000
            rhs = cost * 10 ** (self.qty_scale + self.price_scale) * (10_000 - STOP_BPS)
            if lhs < rhs:
                return [self.sell_order(qty)]
            if self.held_bars >= MAX_HOLD_BARS:
                return [self.sell_order(qty)]

        target = self.target_fraction(z, qty)
        if target is None:
            return []
        held_value = self.value(qty, close)
        want = int(target * equity) - held_value
        room = self.max_weight_bps * equity // 10_000 - held_value
        notional = min(want, cash, room)
        if notional < max(self.min_notional, 1):
            return []
        return [self.buy_order(notional)]

    # -- orders ---------------------------------------------------------------

    def buy_order(self, notional):
        self.order_count += 1
        return {
            "side": "buy",
            "client_id": "o%d" % self.order_count,
            "symbol": self.symbol,
            "notional_quote_units": str(notional),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def sell_order(self, qty):
        self.order_count += 1
        return {
            "side": "sell",
            "client_id": "o%d" % self.order_count,
            "symbol": self.symbol,
            "qty": str(qty),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }


def main():
    bot = None
    out = sys.stdout
    src = sys.stdin.buffer
    while True:
        raw = src.readline()
        if not raw:
            return  # the harness closed the stream
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line.decode("utf-8"))
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            orders = bot.decide(msg)
            reply = {"type": "reply", "seq": msg["seq"], "orders": orders}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()

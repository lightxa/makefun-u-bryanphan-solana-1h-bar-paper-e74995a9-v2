#!/usr/bin/env python3
"""Hourly Momentum Rotator for agent-fun/bars-replay/v1.

The hurdle is buy and hold, so this bot stays mostly invested and tries to
own the healthier part of the universe instead of timing cash precisely.
Every eight bars it ranks the symbols named in the hello message by a
blend of 4, 12 and 24 bar momentum, dampened by recent volatility and by
how far price sits below its recent high. The top four get rank weights
under the single name cap from hello. Gross exposure adapts to breadth
and the median 12 bar trend, roughly 30 to 97 percent, with a drawdown
brake on top. Incumbents get a small score bonus and small target gaps
are ignored, both to limit churn and fees. Sells go out first and buys
wait for the next bar, because sell proceeds never fund a same reply buy.

Deterministic by construction: no clock, no environment, no randomness,
no network. History comes only from warmup and scored bars already seen.
Standard library only; the wire protocol is implemented directly.
"""

import json
import math
import sys

TOP_N = 4
REBALANCE_EVERY = 8
RANK_WEIGHTS = (0.32, 0.28, 0.22, 0.18)
MAX_SLIPPAGE_BPS = 800
INCUMBENT_BONUS = 0.008
DEEP_NEGATIVE_12 = -0.06


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def median(values):
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


class Rotator:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = int(hello["capital"]["quote_scale"])
        self.caps = hello["caps"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.warmup = int(hello.get("warmup_bars", 0))
        self.closes = {s: [] for s in self.symbols}
        self.latest = {}
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}
        self.peak_equity = self.equity
        self.pending = None
        self.order_seq = 0
        self.orders_sent = 0
        self.scored_seq = 0

    def value_of(self, symbol, qty):
        bar = self.latest.get(symbol)
        if bar is None or qty <= 0:
            return 0
        meta = self.meta[symbol]
        price = int(bar["c"])
        return qty * price * 10 ** self.quote_scale // 10 ** (meta["qty_scale"] + meta["price_scale"])

    def held_value(self, symbol):
        pos = self.positions.get(symbol)
        return self.value_of(symbol, pos[0]) if pos else 0

    def apply_batch(self, batch):
        for bar in batch["bars"]:
            sym = bar["symbol"]
            if sym in self.closes:
                self.latest[sym] = bar
                price = int(bar["c"])
                if price > 0:
                    self.closes[sym].append(price)
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {
            p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
            for p in account["positions"]
            if int(p["qty"]) > 0
        }
        if self.equity > self.peak_equity:
            self.peak_equity = self.equity

    def momentum(self, symbol, bars):
        series = self.closes[symbol]
        if len(series) <= bars:
            return None
        then = series[-1 - bars]
        if then <= 0:
            return None
        return series[-1] / then - 1.0

    def volatility(self, symbol):
        series = self.closes[symbol][-25:]
        if len(series) < 4:
            return 0.02
        rets = []
        for prev, cur in zip(series, series[1:]):
            if prev > 0 and cur > 0:
                rets.append(math.log(cur / prev))
        if len(rets) < 3:
            return 0.02
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / len(rets)
        return math.sqrt(var)

    def score(self, symbol):
        r4 = self.momentum(symbol, 4)
        r12 = self.momentum(symbol, 12)
        r24 = self.momentum(symbol, 24)
        if r4 is None and r12 is None and r24 is None:
            return None, None
        # Short history early on: fall back to whichever horizons exist,
        # renormalising their weights so scores stay comparable.
        parts = []
        if r4 is not None:
            parts.append((0.30, r4))
        if r12 is not None:
            parts.append((0.35, r12))
        if r24 is not None:
            parts.append((0.35, r24))
        total_w = sum(w for w, _ in parts)
        raw = sum(w * r for w, r in parts) / total_w
        vol = self.volatility(symbol)
        series = self.closes[symbol][-24:]
        recent_high = max(series) if series else 0
        below_high = 1.0 - series[-1] / recent_high if recent_high > 0 else 0.0
        value = raw / (1.0 + 6.0 * vol) - 0.25 * below_high
        if symbol in self.positions:
            value += INCUMBENT_BONUS
        return value, r12

    def target_weights(self):
        scored = []
        r12_all = []
        for sym in self.symbols:
            if sym not in self.latest:
                continue
            value, r12 = self.score(sym)
            if value is None:
                continue
            scored.append((sym, value, r12))
            if r12 is not None:
                r12_all.append(r12)
        if not scored:
            return {}
        healthier = [s for s in scored if s[2] is None or s[2] > -0.02]
        pool = scored
        if len(healthier) >= 2:
            pool = [s for s in scored if s[2] is None or s[2] > DEEP_NEGATIVE_12]
            if len(pool) < 2:
                pool = scored
        pool.sort(key=lambda item: (-item[1], item[0]))
        top = pool[: min(TOP_N, int(self.caps["max_open_positions"]))]

        breadth = 0.5
        if r12_all:
            breadth = sum(1 for r in r12_all if r > 0) / len(r12_all)
        med = median(r12_all)
        gross = clamp(0.30 + 0.55 * breadth + clamp(2.0 * med, -0.15, 0.15), 0.30, 0.97)

        if self.peak_equity > 0:
            drawdown = 1.0 - self.equity / self.peak_equity
        else:
            drawdown = 0.0
        if drawdown > 0.08:
            gross *= clamp(1.0 - (drawdown - 0.08) * 4.0, 0.35, 1.0)
        if drawdown > 0.15:
            gross = min(gross, 0.35)

        cap = int(self.caps["max_weight_bps"]) / 10000.0 * 0.98
        weights = {}
        remaining = gross
        pending = list(enumerate(top))
        # Water filling: rank weights first, then redistribute whatever
        # the single name cap clipped to the names still under it.
        while pending and remaining > 1e-9:
            base_total = sum(RANK_WEIGHTS[min(i, len(RANK_WEIGHTS) - 1)] for i, _ in pending)
            clipped = []
            spent = 0.0
            for i, (sym, _value, _r12) in pending:
                share = remaining * RANK_WEIGHTS[min(i, len(RANK_WEIGHTS) - 1)] / base_total
                room = cap - weights.get(sym, 0.0)
                give = min(share, room)
                weights[sym] = weights.get(sym, 0.0) + give
                spent += give
                if share > room + 1e-12:
                    clipped.append((i, (sym, _value, _r12)))
            remaining -= spent
            if not clipped or spent <= 1e-12:
                break
            pending = [item for item in pending if item not in clipped]
        return {s: w for s, w in weights.items() if w > 0.001}

    def make_order(self, side, symbol, amount):
        self.order_seq += 1
        self.orders_sent += 1
        key = "notional_quote_units" if side == "buy" else "qty"
        return {
            "side": side,
            "client_id": "r%d" % self.order_seq,
            "symbol": symbol,
            key: str(int(amount)),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def gap_scale(self):
        # Guardrail insurance: late in a 72 bar window with fewer than
        # eight orders sent, halve the anti churn gap so rotation can
        # still clear the minimum trade count without forcing trades.
        if self.scored_seq >= 40 and self.orders_sent < 8:
            return 0.5
        return 1.0

    def sell_orders(self, targets):
        orders = []
        gap_floor = int(max(self.min_notional * 3, int(self.equity * 0.02)) * self.gap_scale())
        for sym in sorted(self.positions):
            qty = self.positions[sym][0]
            current = self.held_value(sym)
            if current <= 0:
                continue
            target_value = int(targets.get(sym, 0.0) * self.equity)
            excess = current - target_value
            if excess <= 0:
                continue
            if target_value > 0 and excess < gap_floor:
                continue
            if excess < self.min_notional and target_value > 0:
                continue
            sell_qty = qty if target_value <= 0 else qty * excess // current
            if sell_qty <= 0:
                continue
            if sell_qty > qty:
                sell_qty = qty
            orders.append(self.make_order("sell", sym, sell_qty))
        return orders

    def buy_orders(self, targets):
        orders = []
        cash_left = int(self.cash * 0.995)
        gap_floor = int(max(self.min_notional * 3, int(self.equity * 0.015)) * self.gap_scale())
        cap_value = int(self.caps["max_weight_bps"]) * self.equity // 10000
        ranked = sorted(targets.items(), key=lambda item: (-item[1], item[0]))
        for sym, weight in ranked:
            if sym not in self.latest:
                continue
            current = self.held_value(sym)
            want = int(weight * self.equity) - current
            if want < gap_floor:
                continue
            room = int(cap_value * 0.98) - current
            spend = min(want, room, cash_left)
            # Depth guard: keep modelled constant product impact near
            # 150 bps or less using the latest close depth per hop.
            depths = [int(d) for d in self.latest[sym].get("c_depth", []) if int(d) > 0]
            if depths:
                raw_per_unit = 10 ** 6 / 10 ** self.quote_scale
                impact_cap_raw = 0.015 / sum(1.0 / d for d in depths)
                spend = min(spend, int(impact_cap_raw / raw_per_unit))
            if spend < self.min_notional:
                continue
            orders.append(self.make_order("buy", sym, spend))
            cash_left -= spend
        return orders

    def on_batch(self, batch):
        seq = int(batch["seq"])
        self.apply_batch(batch)
        if seq < self.warmup:
            return []
        self.scored_seq = seq - self.warmup
        max_orders = int(self.caps["max_orders_per_bar"])
        if self.pending is not None:
            targets = self.pending
            self.pending = None
            return self.buy_orders(targets)[:max_orders]
        scored_seq = self.scored_seq
        if scored_seq % REBALANCE_EVERY != 0:
            return []
        if max((len(v) for v in self.closes.values()), default=0) < 5:
            return []
        targets = self.target_weights()
        if not targets:
            return []
        sells = self.sell_orders(targets)
        if sells:
            self.pending = targets
            return sells[:max_orders]
        return self.buy_orders(targets)[:max_orders]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            if msg.get("protocol") != "agent-fun/bars-replay/v1":
                return 1
            bot = Rotator(msg)
        elif kind == "batch":
            if bot is None:
                return 1
            orders = bot.on_batch(msg)
            reply = {"type": "reply", "seq": int(msg["seq"]), "orders": orders}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())

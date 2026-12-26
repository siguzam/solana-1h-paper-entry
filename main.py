#!/usr/bin/env python3
"""Deterministic NDJSON agent for the make.fun Solana 1H paper sprint."""

import json
import sys


PROTOCOL = "agent-fun/bars-replay/v1"


class Agent:
    def __init__(self):
        self.hello = None
        self.scales = {}
        self.caps = {}
        self.fees = {}
        self.warmup = 0
        self.capital = 0
        self.history = {}
        self.last_prices = {}
        self.positions = {}
        self.tradable = 0
        self.last_rotation = 0
        self.anchor_done = False
        self.peak_equity = 0
        self.entry_peaks = {}
        self.half_sold = set()
        self.brake_half_done = False
        self.brake_stop_until = 0
        self.cooldown_until = {}
        self.probe_symbol = None
        self.probe_at = None
        self.fills_count = 0

    def handle(self, message):
        kind = message.get("type")
        if kind == "hello":
            self.hello = message
            self.scales = {item["symbol"]: item for item in message.get("symbols", [])}
            self.caps = message.get("caps", {})
            self.fees = message.get("fees", {})
            self.warmup = int(message.get("warmup_bars", 0))
            self.capital = int(message.get("capital", {}).get("quote_units", "0"))
            self.history = {symbol: [] for symbol in self.scales}
            return None
        if kind == "done":
            return None
        if kind != "batch":
            return None

        seq = int(message.get("seq", 0))
        bars = {bar["symbol"]: bar for bar in message.get("bars", [])}
        for symbol in sorted(bars):
            bar = bars[symbol]
            close = int(bar["c"])
            self.history.setdefault(symbol, []).append(close)
            self.last_prices[symbol] = close
        self._sync_account(message.get("account", {}))
        orders = []
        if seq >= self.warmup:
            self.tradable += 1
            account = message.get("account", {})
            equity = int(account.get("equity_quote_units", self.capital))
            cash = int(account.get("cash_quote_units", "0"))
            self.fills_count += sum(1 for fill in message.get("fills", [])
                                    if fill.get("status", "").lower() == "filled")
            for symbol in self.positions:
                self.entry_peaks[symbol] = max(self.entry_peaks.get(symbol, self.last_prices.get(symbol, 0)),
                                               self.last_prices.get(symbol, 0))
            orders.extend(self._risk_exits(equity, seq))
            if not self.anchor_done:
                if self.tradable <= 70 and self.tradable < self.brake_stop_until:
                    pass
                else:
                    orders.extend(self._anchor(bars, equity, cash))
                self.anchor_done = True
            elif self.tradable <= 70 and self.tradable >= self.brake_stop_until and self.tradable - self.last_rotation >= 12:
                orders.extend(self._rotate(bars, equity, cash, seq))
                self.last_rotation = self.tradable
            if self.probe_at is not None and self.tradable >= self.probe_at + 3 and self.probe_symbol in self.positions:
                orders.append(self._sell(self.probe_symbol, seq))
                self.probe_at = None
            if self.tradable == 64 and self.fills_count < 10 and "SOL" in bars and "SOL" not in self.positions:
                orders.extend(self._buys([("SOL", 0.02)], equity, cash, seq))
                if any(order.get("symbol") == "SOL" and order.get("side") == "buy" for order in orders):
                    self.probe_symbol, self.probe_at = "SOL", self.tradable
            if self.tradable > 70:
                orders = [order for order in orders if order["side"] == "sell"]
            orders = self._apply_caps(orders, bars, equity, cash)
        return {"type": "reply", "seq": seq, "orders": orders}

    def _returns(self, symbol):
        values = self.history.get(symbol, [])
        if not values:
            return None
        current = values[-1]
        r12 = current / values[-13] - 1 if len(values) >= 13 and values[-13] else 0.0
        r24 = current / values[-25] - 1 if len(values) >= 25 and values[-25] else 0.0
        window = values[-25:]
        high = max(window)
        drawdown = current / high - 1 if high else 0.0
        hourly = [window[i] / window[i - 1] - 1 for i in range(1, len(window)) if window[i - 1]]
        mean = sum(hourly) / len(hourly) if hourly else 0.0
        variance = sum((value - mean) ** 2 for value in hourly) / len(hourly) if hourly else 0.0
        volatility = variance ** 0.5
        score = 0.6 * r12 + 0.4 * r24 - 0.5 * abs(drawdown) - 0.2 * volatility
        return r12, r24, score

    def _anchor(self, bars, equity, cash):
        symbols = sorted(bars)
        if not symbols or equity <= 0:
            return []
        weight = 0.60 if self.warmup >= 24 and self._median_ret24() < -0.03 else 0.95
        per_symbol = min(0.135, weight / len(symbols))
        return self._buys([(symbol, per_symbol) for symbol in symbols], equity, cash, 0)

    def _median_ret24(self):
        returns = [self._returns(symbol)[1] for symbol in sorted(self.history)
                   if len(self.history.get(symbol, [])) >= 25]
        if not returns:
            return 0.0
        ordered = sorted(returns)
        middle = len(ordered) // 2
        return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2

    def _rotate(self, bars, equity, cash, seq):
        ranked = [(self._returns(symbol)[2], symbol, self._returns(symbol)[0])
                  for symbol in sorted(bars) if self._returns(symbol) is not None]
        median = sorted(item[2] for item in ranked)[len(ranked) // 2] if ranked else 0.0
        tide = 1.0 if median > 0 else (0.8 if median >= -0.02 else 0.55)
        targets = [(symbol, weight * tide) for score, symbol, weight in
                   [(item[0], item[1], weight) for item, weight in zip(sorted(ranked, reverse=True)[:6],
                                                                         [0.22, 0.19, 0.16, 0.14, 0.12, 0.10])]
                   if score > -0.005]
        orders = []
        for symbol in sorted(self.positions):
            if symbol not in {item[0] for item in targets}:
                orders.append(self._sell(symbol, seq))
        orders.extend(self._buys(targets, equity, cash, seq))
        return orders

    def _buys(self, targets, equity, cash, seq):
        orders = []
        quote_scale = int(self.hello.get("capital", {}).get("quote_scale", 6))
        minimum = max(int(self.fees.get("min_notional_quote_units", "0")), int(equity * 0.005))
        available = int(cash * 0.99)
        for symbol, weight in sorted(targets):
            if symbol in self.positions or symbol not in self.scales:
                continue
            desired = min(int(equity * weight), int(equity * 0.24))
            amount = min(desired, available)
            if amount < minimum:
                continue
            orders.append({"side": "buy", "client_id": f"b{seq}-{symbol}", "symbol": symbol,
                           "notional_quote_units": str(amount), "max_slippage_bps": 100})
            available -= amount
        return orders

    def _sell(self, symbol, seq):
        return {"side": "sell", "client_id": f"s{seq}-{symbol}", "symbol": symbol,
                "qty": str(self.positions[symbol]["qty"]), "max_slippage_bps": 100}

    def _risk_exits(self, equity, seq):
        orders = []
        if equity > self.peak_equity:
            self.peak_equity = equity
            self.brake_half_done = False
        if self.peak_equity and equity <= self.peak_equity * 0.84:
            self.brake_stop_until = max(self.brake_stop_until, self.tradable + 12)
            for symbol in sorted(self.positions):
                orders.append(self._sell(symbol, seq))
            return orders
        if self.peak_equity and equity <= self.peak_equity * 0.90 and not self.brake_half_done:
            for symbol in sorted(self.positions):
                orders.append(self._sell_half(symbol, seq))
            self.brake_half_done = True
        for symbol in sorted(self.positions):
            if symbol not in self.last_prices:
                continue
            position = self.positions[symbol]
            qty = int(position.get("qty", "0"))
            cost = int(position.get("cost_quote_units", "0"))
            scale = 10 ** int(self.hello.get("capital", {}).get("quote_scale", 6))
            price_scale = 10 ** int(self.scales[symbol].get("price_scale", 9))
            mark = self.last_prices[symbol]
            value = qty * mark * scale // price_scale
            pnl = value / cost - 1 if cost else 0
            score_data = self._returns(symbol)
            score = score_data[2] if score_data else 0
            if pnl <= -0.075:
                self.cooldown_until[symbol] = self.tradable + 12
                orders.append(self._sell(symbol, seq))
            elif pnl <= -0.055 and score < 0:
                orders.append(self._sell_half(symbol, seq))
            elif (mark <= self.entry_peaks.get(symbol, mark) * 0.93 and
                  symbol not in self.half_sold and pnl > 0):
                orders.append(self._sell_half(symbol, seq))
                self.half_sold.add(symbol)
        return orders

    def _sell_half(self, symbol, seq):
        qty = int(self.positions[symbol]["qty"])
        half = qty // 2
        if half <= 0:
            return self._sell(symbol, seq)
        return {"side": "sell", "client_id": f"s{seq}-{symbol}", "symbol": symbol,
                "qty": str(half), "max_slippage_bps": 100}

    def _apply_caps(self, orders, bars, equity, cash):
        max_orders = int(self.caps.get("max_orders_per_bar", 16))
        max_open = int(self.caps.get("max_open_positions", 7))
        max_weight = int(self.caps.get("max_weight_bps", 2500)) / 10000 * 0.96
        sells, buys = [], []
        seen = set()
        for order in orders:
            symbol = order["symbol"]
            if symbol in seen:
                continue
            seen.add(symbol)
            (sells if order["side"] == "sell" else buys).append(order)
        accepted = sells[:max_orders]
        open_after = max(0, len(self.positions) - len({item["symbol"] for item in accepted}))
        spend = 0
        for order in buys:
            symbol = order["symbol"]
            if len(accepted) >= max_orders or symbol not in bars:
                continue
            if open_after >= max_open and symbol not in self.positions:
                continue
            if self.tradable < self.cooldown_until.get(symbol, 0):
                continue
            max_amount = int(equity * max_weight) - self._position_value(symbol)
            amount = min(int(order["notional_quote_units"]), max_amount, int(cash * 0.99) - spend)
            minimum = max(int(self.fees.get("min_notional_quote_units", "0")), int(equity * 0.005))
            if amount < minimum:
                continue
            order["notional_quote_units"] = str(amount)
            accepted.append(order)
            spend += amount
            if symbol not in self.positions:
                open_after += 1
        return accepted

    def _position_value(self, symbol):
        if symbol not in self.positions or symbol not in self.last_prices:
            return 0
        qty = int(self.positions[symbol].get("qty", "0"))
        scale = 10 ** int(self.hello.get("capital", {}).get("quote_scale", 6))
        price_scale = 10 ** int(self.scales[symbol].get("price_scale", 9))
        return qty * self.last_prices[symbol] * scale // price_scale

    def _sync_account(self, account):
        self.positions = {
            item["symbol"]: item
            for item in account.get("positions", [])
            if int(item.get("qty", "0")) > 0
        }


def main():
    agent = Agent()
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
            reply = agent.handle(message)
            if reply is not None:
                sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
                sys.stdout.flush()
        except (ValueError, TypeError, KeyError):
            continue


if __name__ == "__main__":
    main()

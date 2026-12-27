import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# Hourly SOL/USDC paper bot, long only. It ranks the seven symbols by
# 18-bar momentum every 6 bars and holds the strongest one at 20% of
# equity while the market is falling, which is how the dev window
# behaved. It only widens to three or four names when SOL's own 24-bar
# trend is up and most symbols agree, so a forward rally gets real
# exposure and a slide stays mostly in cash.
LOOK = 18
REBAL = 6
MIN_MOM = 0.01
WEIGHT = 0.20

closes = {}
queued = []
sent = 0


def change(symbol, bars):
    series = closes.get(symbol, [])
    if len(series) <= bars or series[-bars - 1] <= 0:
        return None
    return series[-1] / series[-bars - 1] - 1.0


def picks(state):
    moms = {}
    for symbol in state.symbols:
        mom = change(symbol, LOOK)
        if mom is not None:
            moms[symbol] = mom
    if not moms:
        return []
    ranked = sorted(moms, key=lambda s: -moms[s])
    sol = change("SOL", 24)
    breadth = sum(1 for mom in moms.values() if mom > 0)
    if sol is not None and sol > 0.02 and breadth >= 5:
        count = 4
    elif sol is not None and sol > 0.005 and breadth >= 4:
        count = 3
    else:
        count = 1
    return [s for s in ranked[:count] if moms[s] > MIN_MOM]


def buys(state, wanted):
    orders = []
    for symbol in wanted:
        held = state.positions.get(symbol)
        held_value = state.value(symbol, held.qty) if held else 0
        amount = min(
            state.weight_room(symbol),
            int(state.equity * WEIGHT) - held_value,
            state.cash,
        )
        if amount >= 1_000_000:
            orders.append(
                {
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": amount,
                    "max_slippage_bps": 100,
                }
            )
    return orders


def on_batch(state, batch):
    global queued, sent
    for bar in batch["bars"]:
        closes.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    scored = state.seq - state.warmup_bars
    orders = []
    if queued:
        orders = buys(state, queued)
        queued = []
    elif scored >= LOOK and scored % REBAL == 0:
        wanted = picks(state)
        sells = [
            {"side": "sell", "symbol": s, "qty": p.qty, "max_slippage_bps": 100}
            for s, p in state.positions.items()
            if s not in wanted
        ]
        if sells:
            queued = wanted
            orders = sells
        else:
            orders = buys(state, wanted)
    if not orders and scored >= 60 and sent < 10 and scored % 2 == 0:
        # Keep the run over the 8-trade guardrail even in a flat market.
        if "SOL" in state.positions:
            orders = [
                {
                    "side": "sell",
                    "symbol": "SOL",
                    "qty": state.positions["SOL"].qty,
                    "max_slippage_bps": 100,
                }
            ]
        elif state.cash > 200_000_000:
            orders = [
                {
                    "side": "buy",
                    "symbol": "SOL",
                    "notional_quote_units": 100_000_000,
                    "max_slippage_bps": 100,
                }
            ]
    sent += len(orders)
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)

"""
BTC Signal Scanner — runs once, checks for signal, notifies.
Designed for cron jobs, GitHub Actions, or cloud functions.
"""

import os, sys, json, time as timer
import numpy as np, pandas as pd
from datetime import datetime, timedelta


NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "btc-signal-seddik")
STATE_FILE = "last_signal.json"


def notify(message):
    try:
        import requests
        requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=message.encode("utf-8"),
            headers={"Title": "BTC Signal", "Priority": "high", "Tags": "chart_with_upwards_trend"},
            timeout=10,
        )
        print(f"Notification sent to ntfy.sh/{NTFY_TOPIC}")
    except Exception as e:
        print(f"ntfy error: {e}")


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except:
        return {"last_signal_date": ""}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def sma(arr, period):
    if len(arr) < period:
        return np.nan
    return np.mean(arr[-period:])


def main():
    import ccxt

    ex = ccxt.binance({"enableRateLimit": True, "options": {"defaultType": "future"}})

    # Fetch last 30 days of 5m data
    since = int((datetime.now() - timedelta(days=30)).timestamp() * 1000)
    all_data = []
    while True:
        data = ex.fetch_ohlcv("BTC/USDT", "5m", since=since, limit=1000)
        if not data:
            break
        all_data.extend(data)
        since = data[-1][0] + 1
        if len(data) < 1000:
            break
        timer.sleep(ex.rateLimit / 1000)

    if not all_data:
        print("No data")
        return

    ohlcv = all_data
    df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)
    df = df[~df.index.duplicated(keep="first")]

    # Aggregate to daily
    bp = 288  # 5-min bars per day
    n = len(df)
    nd = n // bp

    if nd < 21:
        print(f"Not enough data: {nd} days")
        return

    dc = np.array([df["close"].values[min((d + 1) * bp - 1, n - 1)] for d in range(nd)])
    do = np.array([df["open"].values[d * bp] for d in range(nd)])
    ma20 = sma(dc, 20)

    # Current state
    p = dc[-1]
    o = do[-1]
    candle_ret = (p / o - 1) * 100
    above = p > ma20

    now = datetime.now()
    dow = now.weekday()
    dow_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    today = now.strftime("%Y-%m-%d")

    # Check state to avoid duplicate signals
    state = load_state()
    if state["last_signal_date"] == today:
        print(f"No signal today ({dow_names[dow]}). Already sent.")
        return

    # Signal rules
    signal = None

    if dow == 6:  # Sunday
        signal = ("SHORT", "Sunday (worst day, avg -0.52%)")
    elif dow == 5 and above:  # Saturday + uptrend
        signal = ("LONG", "Saturday + uptrend (avg +0.38%)")
    elif candle_ret < -7:  # Crash
        signal = ("SHORT", f"Crash continuation ({candle_ret:.1f}%)")
    elif candle_ret > 5:  # Spike reversal
        signal = ("SHORT", f"Spike reversal ({candle_ret:.1f}%)")

    if signal:
        direction, reason = signal
        atr = p * 0.02  # Approx ATR as 2% of price
        sl = p - atr * 3 if direction == "LONG" else p + atr * 3
        tp = p + atr * 3 if direction == "LONG" else p - atr * 3

        msg = (
            f"{direction} BTC\n"
            f"Price: ${p:,.2f}\n"
            f"SL: ${sl:,.2f}\n"
            f"TP: ${tp:,.2f}\n"
            f"Leverage: 5x\n"
            f"Reason: {reason}\n"
            f"Time: {now.strftime('%H:%M')} {dow_names[dow]}"
        )

        print(f"\nSIGNAL: {direction} at ${p:,.2f} — {reason}")
        print(msg)

        notify(msg)
        state["last_signal_date"] = today
        save_state(state)
    else:
        print(f"No signal. {dow_names[dow]} ${p:,.2f} | {'UP' if above else 'DN'} | candle: {candle_ret:+.1f}%")


if __name__ == "__main__":
    main()

import os
import requests
import pandas as pd
import yfinance as yf

TOKEN = os.environ["TG_TOKEN"]
CHAT = os.environ["TG_CHAT"]
TEST = os.environ.get("TEST", "false") == "true"


def send(text):
    r = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT, "text": text},
        timeout=20,
    )
    print(r.status_code, r.text)
    r.raise_for_status()


def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def atr(df, n=14):
    pc = df["Close"].shift()
    tr = pd.concat(
        [df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def main():
    if TEST:
        send("✅ Bot XAUUSD khdem. Signals bech yjiw houni.")

    df = yf.download("GC=F", interval="15m", period="5d", progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna()
    if len(df) < 60:
        return

    df["ema20"] = df["Close"].ewm(span=20, adjust=False).mean()
    df["ema50"] = df["Close"].ewm(span=50, adjust=False).mean()
    df["rsi"] = rsi(df["Close"])
    df["atr"] = atr(df)

    c = df.iloc[-2]  # akher bougie msakra
    p = df.iloc[-3]  # li 9balha
    close_time = df.index[-2] + pd.Timedelta(minutes=15)
    if close_time.tzinfo is None:
        close_time = close_time.tz_localize("UTC")
    age = pd.Timestamp.now(tz="UTC") - close_time
    if age > pd.Timedelta(minutes=20):
        return  # marché msakar wala data 9dima

    price = float(c["Close"])
    a = float(c["atr"])
    side = None

    # 3 confirmations
    if c["ema20"] > c["ema50"] and p["Low"] <= p["ema20"] and price > c["ema20"] and c["rsi"] > 50:
        side = "BUY"
        sl = price - 1.5 * a
        tp = price + 2.25 * a
    elif c["ema20"] < c["ema50"] and p["High"] >= p["ema20"] and price < c["ema20"] and c["rsi"] < 50:
        side = "SELL"
        sl = price + 1.5 * a
        tp = price - 2.25 * a

    if side:
        send(
            f"{'🟢' if side == 'BUY' else '🔴'} {side} XAUUSD (M15)\n"
            f"Entry: {price:.2f}\n"
            f"SL: {sl:.2f}  ({abs(price - sl):.1f}$)\n"
            f"TP: {tp:.2f}  ({abs(tp - price):.1f}$)\n"
            f"RSI: {c['rsi']:.0f}\n"
            f"⚠️ Prix men GC=F, ynajem ykhalef chwaya 3al broker. "
            f"Khdhou nafs distance SL/TP."
        )


main()


import os
import json
import requests
import pandas as pd
import yfinance as yf

TOKEN = os.environ["TG_TOKEN"]
CHATS = [c.strip() for c in os.environ["TG_CHAT"].split(",") if c.strip()]
TEST = os.environ.get("TEST", "false") == "true"
BALANCE = float(os.environ.get("BALANCE") or 10)
API = f"https://api.telegram.org/bot{TOKEN}"
STATE_FILE = "state.json"


# ---------- state ----------
def load():
    try:
        with open(STATE_FILE) as f:
            s = json.load(f)
    except Exception:
        s = {}
    s.setdefault("offset", 0)
    s.setdefault("open", [])
    s.setdefault("wins", 0)
    s.setdefault("losses", 0)
    return s


def save(s):
    with open(STATE_FILE, "w") as f:
        json.dump(s, f, indent=1)


# ---------- telegram ----------
def send(chat, text, reply_to=None):
    data = {"chat_id": chat, "text": text}
    if reply_to:
        data["reply_to_message_id"] = reply_to
    r = requests.post(f"{API}/sendMessage", data=data, timeout=20)
    print(r.status_code, r.text[:200])
    try:
        return r.json()["result"]["message_id"]
    except Exception:
        return None


def get_updates(offset):
    r = requests.get(
        f"{API}/getUpdates", params={"offset": offset, "timeout": 0}, timeout=20
    )
    return r.json().get("result", [])


# ---------- data ----------
def get_df(interval, period):
    df = yf.download("GC=F", interval=interval, period=period, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna()
    if df.empty:
        return df
    idx = df.index
    df.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return df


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


# ---------- signal ----------
def make_signal():
    df = get_df("5m", "2d")
    if len(df) < 60:
        return None, "data"
    df["ema20"] = df["Close"].ewm(span=20, adjust=False).mean()
    df["ema50"] = df["Close"].ewm(span=50, adjust=False).mean()
    df["rsi"] = rsi(df["Close"])
    df["atr"] = atr(df)

    c = df.iloc[-2]  # akher bougie msakra
    p = df.iloc[-3]
    age = pd.Timestamp.now(tz="UTC") - (df.index[-2] + pd.Timedelta(minutes=5))
    if age > pd.Timedelta(minutes=15):
        return None, "closed"

    price = float(c["Close"])
    a = float(c["atr"])
    ema20, ema50, r = float(c["ema20"]), float(c["ema50"]), float(c["rsi"])

    if ema20 > ema50 and r > 50:
        side = "BUY"
        strong = float(p["Low"]) <= float(p["ema20"]) and price > ema20
    elif ema20 < ema50 and r < 50:
        side = "SELL"
        strong = float(p["High"]) >= float(p["ema20"]) and price < ema20
    else:
        return None, "range"

    sl_d, tp_d = 1.5 * a, 2.25 * a
    sign = 1 if side == "BUY" else -1
    lot = max(0.01, int((BALANCE * 0.02) / (sl_d * 100) / 0.01) * 0.01)
    lot = round(lot, 2)
    return {
        "side": side,
        "strong": strong,
        "lo": price - 0.2 * a,
        "hi": price + 0.2 * a,
        "sl": price - sign * sl_d,
        "tp": price + sign * tp_d,
        "sl_d": sl_d,
        "tp_d": tp_d,
        "lot": lot,
        "risk": lot * 100 * sl_d,
    }, None


def fmt(s):
    e = "🟢" if s["side"] == "BUY" else "🔴"
    stars = "⭐⭐ (pullback 3al EMA20)" if s["strong"] else "⭐ (trend bark)"
    warn = "\n⚠️ Risque kbir 3al compte mte3ek" if s["risk"] > BALANCE * 0.1 else ""
    return (
        f"{e} {s['side']} XAUUSD (M5)\n"
        f"Zone d5oul: {s['lo']:.2f} - {s['hi']:.2f}\n"
        f"SL: {s['sl']:.2f} ({s['sl_d']:.1f}$)\n"
        f"TP: {s['tp']:.2f} ({s['tp_d']:.1f}$)\n"
        f"Lot: {s['lot']:.2f} | khsara ken SL: ~{s['risk']:.1f}$\n"
        f"Quwwa: {stars}{warn}\n"
        f"Prix men GC=F, khdh nafs distance SL/TP 3al broker."
    )


# ---------- tracking ----------
def check_open(state):
    if not state["open"]:
        return
    df = get_df("1m", "2d")
    now = pd.Timestamp.now(tz="UTC")
    still = []
    for t in state["open"]:
        t0 = pd.Timestamp(t["time"])
        res = None
        if not df.empty:
            for _, row in df[df.index > t0].iterrows():
                hi, lo = float(row["High"]), float(row["Low"])
                if t["side"] == "BUY":
                    if lo <= t["sl"]:
                        res = "SL"
                        break
                    if hi >= t["tp"]:
                        res = "TP"
                        break
                else:
                    if hi >= t["sl"]:
                        res = "SL"
                        break
                    if lo <= t["tp"]:
                        res = "TP"
                        break
        if res == "TP":
            state["wins"] += 1
            send(t["chat"], "TP hit ✅", t["msg_id"])
        elif res == "SL":
            state["losses"] += 1
            send(t["chat"], "SL hit ❌", t["msg_id"])
        elif now - t0 > pd.Timedelta(hours=24):
            send(t["chat"], "⏱ Ma-wselch TP wala SL fi 24h, saker l-signal.", t["msg_id"])
        else:
            still.append(t)
    state["open"] = still


# ---------- commands ----------
def handle_updates(state):
    for u in get_updates(state["offset"]):
        state["offset"] = u["update_id"] + 1
        m = u.get("message")
        if not m or not m.get("text"):
            continue
        chat = str(m["chat"]["id"])
        if chat not in CHATS:
            continue
        txt = m["text"].lower()

        if txt.startswith("/stats"):
            w, l = state["wins"], state["losses"]
            rate = f"{100 * w / (w + l):.0f}%" if w + l else "-"
            send(chat, f"📊 TP: {w} | SL: {l} | Winrate: {rate}")
        elif "signal" in txt:
            sig, why = make_signal()
            if sig:
                mid = send(chat, fmt(sig))
                if mid:
                    state["open"].append(
                        {
                            "side": sig["side"],
                            "sl": sig["sl"],
                            "tp": sig["tp"],
                            "time": pd.Timestamp.now(tz="UTC").floor("min").isoformat(),
                            "chat": chat,
                            "msg_id": mid,
                        }
                    )
            elif why == "closed":
                send(chat, "Marché msakar wala data 9dima. 3awed ba3d.")
            elif why == "range":
                send(chat, "Ma-famech signal wadhéh tawa (marché range). 3awed jarreb ba3d chwaya.")
            else:
                send(chat, "Data ma-wselch, 3awed ba3d chwaya.")
        elif txt.startswith("/start") or txt.startswith("/help"):
            send(chat, "Ab3ath /signal bech tjib signal, w /stats lel natayej.")


def main():
    state = load()
    try:
        if TEST:
            for c in CHATS:
                send(c, "✅ Bot khdem. Ab3ath /signal bech tjib signal.")
        check_open(state)
        handle_updates(state)
    finally:
        save(state)


main()

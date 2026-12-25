
import os
import json
import time
import requests
from datetime import datetime, timezone, timedelta

API_URL = "https://api.abantether.ir/api/v1/manager/otc/ticker"
STATE_FILE = "market_state.json"

EMAIL_URL = os.environ.get("EMAIL_WEBHOOK_URL", "").strip()
EMAIL_TOKEN = os.environ.get("EMAIL_WEBHOOK_TOKEN", "").strip()
EMAIL_TO = os.environ.get("ALERT_EMAIL_TO", "").strip()

STABLES = {"USDT", "USDC", "DAI", "USDE", "FDUSD", "TUSD"}
MAJORS = {"BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE"}
MY_COINS = {"XRP", "GIGA", "MTL", "ALGO"}

MAX_EMAILS_PER_DAY = 3
COOLDOWN_HOURS = 6
MAX_ALERTS = 12

def now():
    return datetime.now(timezone.utc)

def timestamp():
    return now().timestamp()

def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"history": {}, "sent": {}, "daily": {}}

def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)

def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0

def get_markets():
    response = requests.get(API_URL, timeout=30)
    response.raise_for_status()
    payload = response.json()

    markets = payload.get("data", {}).get("markets", [])
    if not isinstance(markets, list) or not markets:
        raise RuntimeError("AbanTether returned no markets")

    return markets

def market_price(item):
    buy = number(item.get("buy_price"))
    sell = number(item.get("sell_price"))

    if buy > 0 and sell > 0:
        return (buy + sell) / 2

    return buy or sell

def historical_change(records, current, hours, tolerance):
    target = timestamp() - hours * 3600

    candidates = [
        record for record in records
        if abs(record["time"] - target) <= tolerance * 60
        and record["price"] > 0
    ]

    if not candidates:
        return None

    old = min(candidates, key=lambda x: abs(x["time"] - target))
    return (current / old["price"] - 1) * 100

def send_email(subject, body):
    if not EMAIL_URL or not EMAIL_TOKEN or not EMAIL_TO:
        raise RuntimeError("Missing email HTTPS configuration")

    payload = {
        "token": EMAIL_TOKEN,
        "to": EMAIL_TO,
        "subject": subject,
        "body": body
    }

    last_error = None

    for attempt in range(1, 4):
        try:
            response = requests.post(
                EMAIL_URL,
                json=payload,
                timeout=30
            )
            response.raise_for_status()

            result = response.json()
            if not result.get("ok"):
                raise RuntimeError(str(result))

            print("EMAIL SENT SUCCESSFULLY")
            return

        except Exception as error:
            last_error = error
            print(f"HTTPS email attempt {attempt} failed: {error}")
            time.sleep(3)

    raise RuntimeError(f"EMAIL FAILED: {last_error}")

def main():
    print("=" * 40)
    print("CRYPTO ALERT ROBOT STARTED")
    print("Connecting to AbanTether...")

    state = load_state()
    current_time = timestamp()
    today = now().strftime("%Y-%m-%d")

    if state.get("daily", {}).get("date") != today:
        state["daily"] = {"date": today, "count": 0}

    markets = get_markets()
    print("Markets checked:", len(markets))

    history = state.setdefault("history", {})
    sent = state.setdefault("sent", {})

    alerts = []

    for item in markets:
        symbol = str(item.get("symbol", "")).upper().strip()
        if not symbol:
            continue

        base = symbol.split("_")[0].split("-")[0].split("/")[0]

        if base in STABLES:
            continue

        price = market_price(item)
        if price <= 0:
            continue

        records = history.setdefault(base, [])

        change_1h = historical_change(records, price, 1, 25)
        change_4h = historical_change(records, price, 4, 45)
        change_24h = historical_change(records, price, 24, 90)

        is_priority = base in MAJORS or base in MY_COINS

        signal = False

        if is_priority:
            if ((change_1h is not None and change_1h >= 1.5)
                or (change_4h is not None and change_4h >= 3)):
                signal = True
        else:
            if (change_4h is not None and change_24h is not None
                and change_4h >= 3 and change_24h >= 5):
                signal = True

        last_sent = sent.get(base, 0)
        cooldown_ok = current_time - last_sent >= COOLDOWN_HOURS * 3600

        if signal and cooldown_ok:
            score = max(
                change_1h or 0,
                change_4h or 0,
                change_24h or 0
            )

            alerts.append({
                "symbol": base,
                "price": price,
                "h1": change_1h,
                "h4": change_4h,
                "h24": change_24h,
                "score": score
            })

        records.append({
            "time": current_time,
            "price": price
        })

        records[:] = [
            r for r in records
            if current_time - r["time"] <= 25 * 3600
        ][-110:]

    alerts.sort(key=lambda x: x["score"], reverse=True)
    alerts = alerts[:MAX_ALERTS]

    print("Potential alerts:", len(alerts))

    # Save market history before attempting email.
    save_state(state)
    print("STATE SAVED")

    if not alerts:
        print("No email needed")
        return

    if state["daily"]["count"] >= MAX_EMAILS_PER_DAY:
        print("Daily email limit reached")
        return

    lines = [
        "CRYPTO MARKET ALERT",
        "AbanTether market scanner",
        "UTC: " + now().strftime("%Y-%m-%d %H:%M"),
        "",
        "Detected opportunities:",
        ""
    ]

    for a in alerts:
        lines.append(f"COIN: {a['symbol']}")
        lines.append(f"Price: {a['price']:.8g}")

        for label, key in [
            ("1H", "h1"),
            ("4H", "h4"),
            ("24H", "h24")
        ]:
            value = a[key]
            if value is not None:
                lines.append(f"{label}: {value:+.2f}%")

        lines.append("----------------------")

    body = "\n".join(lines)

    send_email(
        f"Crypto Alert - {len(alerts)} opportunities",
        body
    )

    for a in alerts:
        sent[a["symbol"]] = current_time

    state["daily"]["count"] += 1
    save_state(state)

    print("Emails sent today:", state["daily"]["count"])
    print("ROBOT FINISHED SUCCESSFULLY")

if __name__ == "__main__":
    main()

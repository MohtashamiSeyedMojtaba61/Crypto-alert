

import os
import json
import time
import smtplib
import requests
from datetime import datetime, timezone
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

API_URL = "https://api.abantether.ir/api/v1/manager/otc/ticker"
STATE_FILE = "market_state.json"

MAJORS = {"BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE"}
MY_COINS = {"XRP", "GIGA", "MTL", "ALGO"}
STABLES = {"USDT", "USDC", "DAI", "USDE", "FDUSD", "TUSD"}

MAX_EMAILS_PER_DAY = 3
COOLDOWN_HOURS = 6


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {"history": [], "sent": {}, "daily": {}}


def save_state(state):
    temp = STATE_FILE + ".tmp"
    with open(temp, "w") as f:
        json.dump(state, f)
    os.replace(temp, STATE_FILE)


def old_price(history, symbol, hours, tolerance_minutes):
    target = time.time() - hours * 3600
    candidates = [
        item for item in history
        if item["ts"] <= target
        and symbol in item["prices"]
        and target - item["ts"] <= tolerance_minutes * 60
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda x: x["ts"])["prices"][symbol]


def change(now_price, before):
    if before is None or before <= 0:
        return None
    return (now_price / before - 1) * 100


def send_email(subject, body):
    address = os.environ["GMAIL_ADDRESS"].strip()
    password = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "").strip()
    recipient = os.environ["GMAIL_TO"].strip()

    msg = MIMEMultipart()
    msg["From"] = address
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain", "utf-8"))

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(address, password)
        server.send_message(msg)


def main():
    response = requests.get(API_URL, timeout=25)
    response.raise_for_status()
    payload = response.json()
    markets = payload.get("data", {}).get("markets", {})

    if not markets:
        raise RuntimeError("Market data is empty")

    prices = {}

    for market_id, item in markets.items():
        try:
            symbol = str(item.get("symbol", market_id)).upper()
            buy = float(item["buy_price"])
            sell = float(item["sell_price"])

            if buy > 0 and sell > 0:
                prices[symbol] = (buy + sell) / 2

        except (ValueError, TypeError, KeyError):
            continue

    if not prices:
        raise RuntimeError("No valid prices found")

    state = load_state()
    history = state.get("history", [])
    now = time.time()
    now_text = datetime.now(timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC"
    )

    candidates = []

    for symbol, price in prices.items():

        if symbol in STABLES:
            continue

        p1 = old_price(history, symbol, 1, 25)
        p4 = old_price(history, symbol, 4, 45)
        p24 = old_price(history, symbol, 24, 90)

        c1 = change(price, p1)
        c4 = change(price, p4)
        c24 = change(price, p24)

        is_priority = symbol in MAJORS or symbol in MY_COINS

        priority_signal = (
            is_priority and (
                (c1 is not None and c1 >= 1.5)
                or (c4 is not None and c4 >= 3.0)
            )
        )

        growth_signal = (
            not is_priority
            and c4 is not None
            and c24 is not None
            and c4 >= 3.0
            and c24 >= 5.0
        )

        if not (priority_signal or growth_signal):
            continue

        last_sent = state.get("sent", {}).get(symbol, 0)

        if now - last_sent < COOLDOWN_HOURS * 3600:
            continue

        candidates.append({
            "symbol": symbol,
            "price": price,
            "c1": c1,
            "c4": c4,
            "c24": c24,
            "group": (
                "اصلی / دارایی قبلی"
                if is_priority else "رشد قدرتمند"
            )
        })

    candidates.sort(
        key=lambda x: (
            x["c4"] if x["c4"] is not None else -999,
            x["c24"] if x["c24"] is not None else -999
        ),
        reverse=True
    )

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    daily = state.get("daily", {})

    if daily.get("date") != today:
        daily = {"date": today, "count": 0}

    sent_count = daily.get("count", 0)

    print("Time:", now_text)
    print("Markets checked:", len(prices))
    print("Potential alerts:", len(candidates))
    print("Emails already sent today:", sent_count)

    if candidates and sent_count < MAX_EMAILS_PER_DAY:

        selected = candidates[:12]

        lines = [
            "گزارش فرصت‌های بازار آبان‌تتر",
            now_text,
            "",
            "این موارد برای بررسی بیشتر شناسایی شده‌اند؛ سیگنال قطعی خرید نیستند.",
            ""
        ]

        for coin in selected:

            lines.append(
                f"نماد: {coin['symbol']} | گروه: {coin['group']}"
            )

            lines.append(
                f"قیمت میانی خرید و فروش: {coin['price']:.10g}"
            )

            for label, key in [
                ("تغییر ۱ ساعته", "c1"),
                ("تغییر ۴ ساعته", "c4"),
                ("تغییر ۲۴ ساعته", "c24")
            ]:

                value = coin[key]

                lines.append(
                    f"{label}: {value:+.2f}%"
                    if value is not None
                    else f"{label}: داده کافی نیست"
                )

            lines.append("")

        lines.append(
            "برای تصمیم معامله، حجم، نقدشوندگی، نمودار و حد ضرر "
            "باید جداگانه بررسی شوند."
        )

        send_email(
            f"Crypto Alert - {len(selected)} فرصت احتمالی",
            "\n".join(lines)
        )

        for coin in selected:
            state.setdefault("sent", {})[coin["symbol"]] = now

        daily["count"] = sent_count + 1
        state["daily"] = daily

        print("Email sent:", len(selected), "coins")

    else:
        print("No email needed")

    history.append({
        "ts": now,
        "prices": prices
    })

    state["history"] = history[-100:]

    save_state(state)


if __name__ == "__main__":
    main()

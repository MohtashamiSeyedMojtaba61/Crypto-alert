
import os
import json
import time
import ssl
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
    default = {
        "history": [],
        "sent": {},
        "daily": {},
        "test_email_sent": False
    }

    if not os.path.exists(STATE_FILE):
        return default

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)

        for key, value in default.items():
            saved.setdefault(key, value)

        return saved

    except Exception as e:
        print("State load warning:", str(e), flush=True)
        return default


def save_state(state):
    temp = STATE_FILE + ".tmp"

    with open(temp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)

    os.replace(temp, STATE_FILE)
    print("STATE SAVED", flush=True)


def send_email(subject, body):
    address = os.environ["GMAIL_ADDRESS"].strip()
    password = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "").strip()
    recipient = os.environ["GMAIL_TO"].strip()

    msg = MIMEMultipart()
    msg["From"] = address
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain", "utf-8"))

    context = ssl.create_default_context()
    errors = []

    # Method 1: STARTTLS port 587
    for attempt in range(2):
        try:
            print(f"Gmail port 587 attempt {attempt + 1}", flush=True)

            with smtplib.SMTP(
                "smtp.gmail.com", 587, timeout=30
            ) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                server.login(address, password)
                server.send_message(msg)

            print("EMAIL SENT via port 587", flush=True)
            return True

        except Exception as e:
            error = f"Port 587: {type(e).__name__}: {e}"
            errors.append(error)
            print(error, flush=True)
            time.sleep(3)

    # Method 2: SSL port 465
    for attempt in range(2):
        try:
            print(f"Gmail port 465 attempt {attempt + 1}", flush=True)

            with smtplib.SMTP_SSL(
                "smtp.gmail.com",
                465,
                timeout=30,
                context=context
            ) as server:
                server.login(address, password)
                server.send_message(msg)

            print("EMAIL SENT via port 465", flush=True)
            return True

        except Exception as e:
            error = f"Port 465: {type(e).__name__}: {e}"
            errors.append(error)
            print(error, flush=True)
            time.sleep(3)

    raise RuntimeError(
        "GMAIL SEND FAILED:\n" + "\n".join(errors)
    )


def old_price(history, symbol, hours, tolerance_minutes):
    target = time.time() - hours * 3600

    candidates = [
        item for item in history
        if item.get("ts", 0) <= target
        and symbol in item.get("prices", {})
        and target - item["ts"] <= tolerance_minutes * 60
    ]

    if not candidates:
        return None

    latest = max(candidates, key=lambda x: x["ts"])
    return latest["prices"][symbol]


def change(now_price, before):
    if before is None or before <= 0:
        return None

    return (now_price / before - 1) * 100


def main():
    print("=" * 40, flush=True)
    print("CRYPTO ALERT ROBOT STARTED", flush=True)

    state = load_state()
    history = state.get("history", [])
    email_error = None

    print("Connecting to AbanTether...", flush=True)

    response = requests.get(API_URL, timeout=30)
    response.raise_for_status()

    payload = response.json()
    markets = payload.get("data", {}).get("markets", {})

    if not markets:
        raise RuntimeError("AbanTether returned empty market data")

    prices = {}

    for market_id, item in markets.items():
        try:
            symbol = str(
                item.get("symbol", market_id)
            ).upper()

            buy = float(item["buy_price"])
            sell = float(item["sell_price"])

            if buy > 0 and sell > 0:
                prices[symbol] = (buy + sell) / 2

        except (ValueError, TypeError, KeyError):
            continue

    if not prices:
        raise RuntimeError("No valid market prices found")

    now = time.time()

    now_text = datetime.now(timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC"
    )

    print("Time:", now_text, flush=True)
    print("Markets checked:", len(prices), flush=True)
    print("History records:", len(history), flush=True)

    # First successful run: send a test email
    if not state.get("test_email_sent", False):
        try:
            send_email(
                "Crypto Alert - Email Test",
                "ربات پایش بازار آبان‌تتر اجرا شده است.\n"
                "اتصال به بازار برقرار است.\n"
                "این ایمیل برای آزمایش ارسال است."
            )

            state["test_email_sent"] = True
            print("TEST EMAIL SENT", flush=True)

        except Exception as e:
            email_error = str(e)
            print("TEST EMAIL FAILED:", email_error, flush=True)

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

        is_priority = (
            symbol in MAJORS or symbol in MY_COINS
        )

        priority_signal = (
            is_priority and (
                (c1 is not None and c1 >= 1.5)
                or
                (c4 is not None and c4 >= 3.0)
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

    print("Potential alerts:", len(candidates), flush=True)
    print("Emails sent today:", sent_count, flush=True)

    # Send market report
    if candidates and sent_count < MAX_EMAILS_PER_DAY:

        selected = candidates[:12]

        lines = [
            "گزارش فرصت‌های بازار آبان‌تتر",
            now_text,
            "",
            "این موارد فرصت احتمالی هستند، نه سیگنال قطعی خرید.",
            ""
        ]

        for coin in selected:
            lines.append(
                f"نماد: {coin['symbol']} | گروه: {coin['group']}"
            )

            lines.append(
                f"قیمت میانی: {coin['price']:.10g}"
            )

            for label, key in [
                ("تغییر ۱ ساعته", "c1"),
                ("تغییر ۴ ساعته", "c4"),
                ("تغییر ۲۴ ساعته", "c24")
            ]:
                value = coin[key]

                if value is not None:
                    lines.append(
                        f"{label}: {value:+.2f}%"
                    )
                else:
                    lines.append(
                        f"{label}: داده کافی نیست"
                    )

            lines.append("")

        lines.append(
            "قبل از معامله، نقدشوندگی، نمودار و حد ضرر را بررسی کنید."
        )

        if email_error is None:
            try:
                send_email(
                    f"Crypto Alert - {len(selected)} فرصت احتمالی",
                    "\n".join(lines)
                )

                for coin in selected:
                    state.setdefault("sent", {})[
                        coin["symbol"]
                    ] = now

                daily["count"] = sent_count + 1

                print("ALERT EMAIL SENT", flush=True)

            except Exception as e:
                email_error = str(e)
                print("ALERT EMAIL FAILED:", email_error, flush=True)

        else:
            print(
                "Market email skipped because test email failed",
                flush=True
            )

    else:
        print("No email needed", flush=True)

    state["daily"] = daily

    # Save market history
    history.append({
        "ts": now,
        "prices": prices
    })

    state["history"] = history[-120:]

    # Save even if Gmail fails
    save_state(state)

    if email_error:
        raise RuntimeError(
            "Market scan succeeded, but Gmail failed:\n"
            + email_error
        )

    print("ROBOT FINISHED SUCCESSFULLY", flush=True)
    print("=" * 40, flush=True)


if __name__ == "__main__":
    main()

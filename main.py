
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
MAX_ALERTS = 12


def now():
    return datetime.now(timezone.utc)


def timestamp():
    return time.time()


def load_state():
    default = {
        "history": {},
        "sent": {},
        "daily": {},
        "test_email_sent": False
    }

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)

        if not isinstance(saved, dict):
            return default

        # Protect against incompatible older state formats.
        if not isinstance(saved.get("history"), dict):
            saved["history"] = {}

        if not isinstance(saved.get("sent"), dict):
            saved["sent"] = {}

        if not isinstance(saved.get("daily"), dict):
            saved["daily"] = {}

        saved.setdefault("test_email_sent", False)
        return saved

    except (OSError, ValueError):
        return default


def save_state(state):
    temp_file = STATE_FILE + ".tmp"

    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)

    os.replace(temp_file, STATE_FILE)
    print("STATE SAVED", flush=True)


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def get_markets():
    print("Downloading AbanTether market data...", flush=True)

    response = requests.get(API_URL, timeout=30)
    response.raise_for_status()

    payload = response.json()

    data = payload.get("data", {})
    markets = data.get("markets", {})

    # The API may return a dictionary or a list.
    if isinstance(markets, dict):
        result = list(markets.values())

    elif isinstance(markets, list):
        result = markets

    else:
        raise RuntimeError(
            "Unexpected AbanTether markets format: "
            + type(markets).__name__
        )

    if not result:
        raise RuntimeError(
            "AbanTether returned empty market data"
        )

    return result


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
        if isinstance(record, dict)
        and record.get("price", 0) > 0
        and abs(record.get("time", 0) - target)
        <= tolerance * 60
    ]

    if not candidates:
        return None

    old = min(
        candidates,
        key=lambda x: abs(x["time"] - target)
    )

    return (current / old["price"] - 1) * 100


def send_email(subject, body):
    address = os.environ.get("GMAIL_ADDRESS", "").strip()
    password = os.environ.get(
        "GMAIL_APP_PASSWORD", ""
    ).replace(" ", "").strip()
    recipient = os.environ.get("GMAIL_TO", "").strip()

    if not address or not password or not recipient:
        raise RuntimeError(
            "Gmail configuration is missing. "
            "Check GMAIL_ADDRESS, GMAIL_TO and "
            "GMAIL_APP_PASSWORD in GitHub Secrets."
        )

    msg = MIMEMultipart()
    msg["From"] = address
    msg["To"] = recipient
    msg["Subject"] = subject

    msg.attach(MIMEText(body, "plain", "utf-8"))

    context = ssl.create_default_context()
    errors = []

    # Method 1: Gmail STARTTLS, port 587.
    for attempt in range(1, 3):
        try:
            print(
                f"Gmail port 587 attempt {attempt}",
                flush=True
            )

            server = smtplib.SMTP(
                "smtp.gmail.com", 587, timeout=30
            )

            try:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                server.login(address, password)
                server.send_message(msg)
            finally:
                try:
                    server.quit()
                except Exception:
                    pass

            print("EMAIL SENT via port 587", flush=True)
            return True

        except Exception as error:
            message = (
                f"Port 587: {type(error).__name__}: {error}"
            )
            errors.append(message)
            print(message, flush=True)
            time.sleep(3)

    # Method 2: Gmail SSL, port 465.
    for attempt in range(1, 3):
        try:
            print(
                f"Gmail port 465 attempt {attempt}",
                flush=True
            )

            server = smtplib.SMTP_SSL(
                "smtp.gmail.com",
                465,
                timeout=30,
                context=context
            )

            try:
                server.login(address, password)
                server.send_message(msg)
            finally:
                try:
                    server.quit()
                except Exception:
                    pass

            print("EMAIL SENT via port 465", flush=True)
            return True

        except Exception as error:
            message = (
                f"Port 465: {type(error).__name__}: {error}"
            )
            errors.append(message)
            print(message, flush=True)
            time.sleep(3)

    raise RuntimeError(
        "GMAIL SEND FAILED:\n" + "\n".join(errors)
    )


def main():
    print("=" * 40, flush=True)
    print("CRYPTO ALERT ROBOT STARTED", flush=True)
    print("Connecting to AbanTether...", flush=True)

    state = load_state()
    history = state["history"]
    sent = state["sent"]

    current_time = timestamp()
    today = now().strftime("%Y-%m-%d")

    if state["daily"].get("date") != today:
        state["daily"] = {
            "date": today,
            "count": 0
        }

    markets = get_markets()

    print("Markets checked:", len(markets), flush=True)

    alerts = []
    valid_prices = 0

    for item in markets:
        if not isinstance(item, dict):
            continue

        symbol = str(item.get("symbol", "")).upper().strip()

        if not symbol:
            continue

        base = (
            symbol.split("_")[0]
            .split("-")[0]
            .split("/")[0]
        )

        if base in STABLES:
            continue

        price = market_price(item)

        if price <= 0:
            continue

        valid_prices += 1

        records = history.setdefault(base, [])

        if not isinstance(records, list):
            records = []
            history[base] = records

        change_1h = historical_change(
            records, price, 1, 25
        )

        change_4h = historical_change(
            records, price, 4, 45
        )

        change_24h = historical_change(
            records, price, 24, 90
        )

        is_priority = (
            base in MAJORS or base in MY_COINS
        )

        signal = False

        if is_priority:
            if (
                (change_1h is not None and change_1h >= 1.5)
                or
                (change_4h is not None and change_4h >= 3)
            ):
                signal = True

        else:
            if (
                change_4h is not None
                and change_24h is not None
                and change_4h >= 3
                and change_24h >= 5
            ):
                signal = True

        last_sent = number(sent.get(base, 0))

        cooldown_ok = (
            current_time - last_sent
            >= COOLDOWN_HOURS * 3600
        )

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
            record for record in records
            if current_time - record["time"] <= 25 * 3600
        ][-110:]

    if valid_prices == 0:
        raise RuntimeError(
            "Market data received, but no valid prices found."
        )

    alerts.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    alerts = alerts[:MAX_ALERTS]

    print("Valid prices:", valid_prices, flush=True)
    print("Potential alerts:", len(alerts), flush=True)

    # Save history before attempting email.
    save_state(state)

    # Send one test email on the first successful connection.
    if not state.get("test_email_sent", False):
        print("Sending first Gmail test email...", flush=True)

        send_email(
            "Crypto Alert - Gmail Test",
            "ربات پایش بازار آبان‌تتر فعال است.\n"
            "اتصال به بازار برقرار شده است.\n"
            "ارسال ایمیل از طریق Gmail با موفقیت انجام شد."
        )

        state["test_email_sent"] = True
        save_state(state)

        print("GMAIL TEST EMAIL CONFIRMED", flush=True)

    if not alerts:
        print("No market alert needed.", flush=True)
        print("ROBOT FINISHED SUCCESSFULLY", flush=True)
        return

    if state["daily"]["count"] >= MAX_EMAILS_PER_DAY:
        print("Daily email limit reached.", flush=True)
        return

    lines = [
        "گزارش فرصت‌های بازار آبان‌تتر",
        "زمان: " + now().strftime("%Y-%m-%d %H:%M UTC"),
        "",
        "این موارد فرصت احتمالی هستند، نه سیگنال قطعی خرید.",
        ""
    ]

    for alert in alerts:
        lines.append("نماد: " + alert["symbol"])
        lines.append(
            f"قیمت میانی: {alert['price']:.10g}"
        )

        for label, key in [
            ("تغییر ۱ ساعته", "h1"),
            ("تغییر ۴ ساعته", "h4"),
            ("تغییر ۲۴ ساعته", "h24")
        ]:
            value = alert[key]

            if value is not None:
                lines.append(
                    f"{label}: {value:+.2f}%"
                )

        lines.append("----------------------")

    lines.append(
        "قبل از معامله، نقدشوندگی و حد ضرر را بررسی کنید."
    )

    send_email(
        f"Crypto Alert - {len(alerts)} opportunities",
        "\n".join(lines)
    )

    for alert in alerts:
        sent[alert["symbol"]] = current_time

    state["daily"]["count"] += 1

    save_state(state)

    print(
        "Emails sent today:",
        state["daily"]["count"],
        flush=True
    )

    print("ROBOT FINISHED SUCCESSFULLY", flush=True)
    print("=" * 40, flush=True)


if __name__ == "__main__":
    main()

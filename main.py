
import requests
from datetime import datetime

url = "https://api.abantether.ir/api/v1/manager/otc/ticker"

try:
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    data = r.json()

    print("زمان بررسی:", datetime.now())

    text = str(data)
    for coin in ["BTC", "ETH", "XRP", "LINK"]:
        if coin in text:
            print(coin, "در اطلاعات بازار پیدا شد")

except Exception as e:
    print("خطا:", e)

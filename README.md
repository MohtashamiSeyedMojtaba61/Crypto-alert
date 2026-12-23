import requests
from datetime import datetime, timezone

URL = "https://api.abantether.com/v1/market/stats"

try:
    response = requests.get(URL, timeout=20)
    response.raise_for_status()
    data = response.json()

    print("زمان بررسی:", datetime.now(timezone.utc))
    print("اطلاعات بازار:")
    print(data)

except Exception as error:
    print("خطا در دریافت اطلاعات:", error)

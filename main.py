

import requests
from datetime import datetime, timezone

url = "https://api.abantether.com/v1/market/stats"

print("TEST: Python is running")
print("Time:", datetime.now(timezone.utc))

try:
    response = requests.get(url, timeout=20)

    print("HTTP Status:", response.status_code)
    print("Market Data:")
    print(response.text[:5000])

    response.raise_for_status()

except Exception as error:
    print("ERROR:", repr(error))
    raise

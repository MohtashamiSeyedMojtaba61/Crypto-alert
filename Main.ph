import requests
from datetime import datetime, timezone

url = "https://api.abantether.com/v1/market/stats"

try:
    r = requests.get(url, timeout=20)
    print("HTTP Status:", r.status_code)
    print("TEST: program is running")
    print("Time:", datetime.now(timezone.utc))
    print("Market Data:", r.text[:5000])
    r.raise_for_status()
except Exception as e:
    print("ERROR:", repr(e))
    raise

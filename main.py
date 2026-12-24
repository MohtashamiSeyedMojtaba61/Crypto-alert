

import requests
import json
from datetime import datetime, timezone

url = "https://api.abantether.ir/api/v1/manager/otc/ticker"

try:
    r = requests.get(url, timeout=20)
    print("HTTP Status:", r.status_code)
    r.raise_for_status()

    data = r.json()

    print("Check time:", datetime.now(timezone.utc))
    print("Response type:", type(data).__name__)
    print("Market data:")

    print(json.dumps(data, ensure_ascii=False, indent=2)[:12000])

except Exception as e:
    print("ERROR:", repr(e))
    raise

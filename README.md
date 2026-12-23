import time
import requests

URL = "https://api.abantether.com/v1/market/stats"

while True:
    try:
        response = requests.get(URL, timeout=15)
        print(response.status_code, response.text[:500])
    except Exception as error:
        print("Error:", error)

    time.sleep(60)

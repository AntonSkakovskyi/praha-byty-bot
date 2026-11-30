import time

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "cs-CZ,cs;q=0.9,uk;q=0.8"})


def request(method: str, url: str, retries: int = 2, **kw) -> requests.Response:
    kw.setdefault("timeout", 25)
    last = None
    for attempt in range(retries + 1):
        try:
            r = session.request(method, url, **kw)
            if r.status_code >= 500 or r.status_code == 429:
                raise requests.HTTPError(f"HTTP {r.status_code} {url}")
            return r
        except requests.RequestException as e:  # мережа / 5xx — пробуємо ще
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise last


def get_json(url: str, **kw):
    r = request("GET", url, **kw)
    r.raise_for_status()
    return r.json()


def get_text(url: str, **kw) -> str:
    r = request("GET", url, **kw)
    r.raise_for_status()
    return r.text


def polite_pause(sec: float = 0.4):
    time.sleep(sec)

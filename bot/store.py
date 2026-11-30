"""Стан між запусками: які оголошення вже бачили, помилки джерел."""
from __future__ import annotations

import json
import os
import time

PATH = os.getenv("STATE_PATH", "state/state.json")
KEEP_DAYS = 45


def load() -> dict:
    try:
        with open(PATH, encoding="utf-8") as f:
            s = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        s = {}
    s.setdefault("seen", {})          # id -> unix time
    s.setdefault("errors", {})        # source -> поспіль невдалих запусків
    return s


def save(s: dict) -> None:
    cutoff = time.time() - KEEP_DAYS * 86400
    s["seen"] = {k: v for k, v in s["seen"].items() if v >= cutoff}
    os.makedirs(os.path.dirname(PATH) or ".", exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False)

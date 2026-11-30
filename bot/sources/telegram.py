"""Публічні Telegram-канали через веб-превʼю t.me/s/<channel> (без API-ключів)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from .. import http, textparse as tp
from ..models import Listing


MAX_AGE_DAYS = 21


def _too_old(msg) -> bool:
    tag = msg.select_one("time[datetime]")
    if not tag:
        return False
    try:
        posted = datetime.fromisoformat(tag["datetime"].replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - posted).days > MAX_AGE_DAYS
    except (ValueError, TypeError):
        return False


def parse_channel(html: str, channel: str) -> list[Listing]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for msg in soup.select("div.tgme_widget_message[data-post]"):
        post = msg["data-post"]  # "channel/12345"
        body = msg.select_one(".tgme_widget_message_text")
        if not body or _too_old(msg):
            continue
        for br in body.find_all("br"):
            br.replace_with("\n")
        text = body.get_text("", strip=False).strip()
        if len(text) < 40:
            continue
        p = tp.parse_prices(text)
        rent = p["rent"]
        if rent and p["per_person"]:
            rent *= 2  # «з особи» — рахуємо на двох
        first_line = text.split("\n", 1)[0][:120]
        image = None
        wrap = msg.select_one(".tgme_widget_message_photo_wrap")
        if wrap and wrap.get("style"):
            m = re.search(r"url\(['\"]?(.*?)['\"]?\)", wrap["style"])
            image = m.group(1) if m else None
        disp = tp.disposition_from_text(text)
        out.append(Listing(
            id=f"tg:{post}", source=f"tg:@{channel}", url=f"https://t.me/{post}",
            title=first_line, disposition=disp, rent=rent, fees=p["fees"], deposit=p["deposit"],
            commission=p["commission"], description=text, is_room=disp == "pokoj",
            district="Praha",  # канали празькі; точний район шукаємо в тексті
            image=image, contact=tp.extract_tg_user(text, {channel.lower()}),
        ))
    return out


def fetch_channel(channel: str) -> list[Listing]:
    html = http.get_text(f"https://t.me/s/{channel}")
    return parse_channel(html, channel)


def detail(l: Listing) -> Listing:
    return l

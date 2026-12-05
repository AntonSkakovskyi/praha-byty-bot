"""Публічні Telegram-канали через веб-превʼю t.me/s/<channel> (без API-ключів).

Гортаємо назад (?before=<id>) до останнього вже баченого поста або до MAX_AGE_DAYS, не більше MAX_PAGES.
По кожному каналу рахуємо, скільки постів побачили і чому відкинули, щоб «0» завжди мав пояснення.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from .. import http, textparse as tp
from ..models import Listing


MAX_AGE_DAYS = 21
MAX_PAGES = 5
MIN_TEXT = 40

# діагностика останнього fetch_channel по кожному каналу
last_stats: dict[str, dict] = {}


def _posted(msg) -> datetime | None:
    tag = msg.select_one("time[datetime]")
    if not tag:
        return None
    try:
        return datetime.fromisoformat(tag["datetime"].replace("Z", "+00:00"))
    except (ValueError, TypeError, KeyError):
        return None


def _too_old(posted: datetime | None, now: datetime) -> bool:
    return posted is not None and (now - posted).days > MAX_AGE_DAYS


def _post_id(post: str) -> int:
    try:
        return int(post.rsplit("/", 1)[1])
    except (IndexError, ValueError):
        return 0


def new_stats() -> dict:
    return {"pages": 0, "raw": 0, "no_text": 0, "too_old": 0, "short": 0, "seen_before": 0, "parsed": 0,
            "newest_id": 0, "newest_date": None}


def parse_page(html: str, channel: str, last_id: int = 0, stats: dict | None = None,
               now: datetime | None = None) -> tuple[list[Listing], dict, int, datetime | None, bool]:
    """Одна сторінка t.me/s. Повертає (оголошення, статистика, найменший id, найстаріша дата, чи є старіші)."""
    now = now or datetime.now(timezone.utc)
    stats = stats if stats is not None else new_stats()
    soup = BeautifulSoup(html, "html.parser")
    out, min_id, oldest = [], 0, None
    for msg in soup.select("div.tgme_widget_message[data-post]"):
        post = msg["data-post"]  # "channel/12345"
        pid = _post_id(post)
        posted = _posted(msg)
        stats["raw"] += 1
        min_id = pid if not min_id else min(min_id, pid)
        if posted and (oldest is None or posted < oldest):
            oldest = posted
        if pid > stats["newest_id"]:
            stats["newest_id"] = pid
            stats["newest_date"] = posted.isoformat() if posted else None
        if last_id and pid <= last_id:
            stats["seen_before"] += 1
            continue
        body = msg.select_one(".tgme_widget_message_text")
        if not body:
            stats["no_text"] += 1  # лише фото / відео / службове повідомлення
            continue
        if _too_old(posted, now):
            stats["too_old"] += 1
            continue
        for br in body.find_all("br"):
            br.replace_with("\n")
        text = body.get_text("", strip=False).strip()
        if len(text) < MIN_TEXT:
            stats["short"] += 1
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
        stats["parsed"] += 1
        out.append(Listing(
            id=f"tg:{post}", source=f"tg:@{channel}", url=f"https://t.me/{post}",
            title=first_line, disposition=disp, rent=rent, fees=p["fees"], deposit=p["deposit"],
            commission=p["commission"], description=text, is_room=disp == "pokoj",
            district="Praha",  # канали празькі; точний район шукаємо в тексті
            image=image, contact=tp.extract_tg_user(text, {channel.lower()}),
            published=posted.isoformat() if posted else None,
        ))
    has_more = soup.select_one("a.tme_messages_more[data-before]") is not None
    return out, stats, min_id, oldest, has_more


def parse_channel(html: str, channel: str) -> list[Listing]:
    return parse_page(html, channel)[0]


def fetch_channel(channel: str, last_id: int = 0) -> list[Listing]:
    """Нові пости каналу; діагностика — у last_stats[channel]."""
    now = datetime.now(timezone.utc)
    stats = new_stats()
    last_stats[channel] = stats
    out: list[Listing] = []
    url = f"https://t.me/s/{channel}"
    while stats["pages"] < MAX_PAGES:
        items, _, min_id, oldest, has_more = parse_page(http.get_text(url), channel, last_id, stats, now)
        stats["pages"] += 1
        out += items
        if (not has_more or not min_id or (last_id and min_id <= last_id)
                or (oldest and _too_old(oldest, now))):
            break
        http.polite_pause()
        url = f"https://t.me/s/{channel}?before={min_id}"
    return list({l.id: l for l in out}.values())


def describe(channel: str, stats: dict, now: datetime | None = None) -> str:
    """Людське пояснення, чому з каналу стільки оголошень."""
    now = now or datetime.now(timezone.utc)
    parts = [f"сторінок {stats['pages']}", f"постів {stats['raw']}", f"без тексту {stats['no_text']}",
             f"старших за {MAX_AGE_DAYS} дн. {stats['too_old']}", f"коротких {stats['short']}"]
    if stats.get("seen_before"):
        parts.append(f"уже бачених {stats['seen_before']}")
    parts.append(f"розібрано {stats['parsed']}")
    text = ", ".join(parts)
    if stats.get("newest_date"):
        newest = datetime.fromisoformat(stats["newest_date"])
        text += f"; останній пост {newest:%d.%m.%Y}"
        if (now - newest).days > MAX_AGE_DAYS:
            text += " — канал, схоже, неактивний"
    elif not stats["raw"]:
        text += "; сторінка без постів — канал закритий, перейменований або без веб-превʼю"
    return text


def detail(l: Listing) -> Listing:
    return l

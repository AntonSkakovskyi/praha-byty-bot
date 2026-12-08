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


# анонси в каналах ведуть сюди; там повний опис і поля «Стоимость / Залог / Площадь…»
FULL_TEXT_SITES = re.compile(r"^https?://(www\.)?inzerko\.cz/show/", re.I)
INZERKO_FIELDS = {"Стоимость", "Залог", "Арендодатель", "Адрес", "Площадь", "Тип жилья", "Мебель",
                  "Пометка к цене", "Тип объявления", "Свободно с", "Коммунальные услуги"}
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
        more = next((a["href"] for a in msg.select("a[href]") if FULL_TEXT_SITES.match(a["href"])), None)
        stats["parsed"] += 1
        out.append(Listing(
            id=f"tg:{post}", source=f"tg:@{channel}", url=f"https://t.me/{post}",
            title=first_line, disposition=disp, rent=rent, fees=p["fees"], deposit=p["deposit"],
            commission=p["commission"], description=text, is_room=disp == "pokoj",
            district="Praha",  # канали празькі; точний район шукаємо в тексті
            image=image, contact=tp.extract_tg_user(text, {channel.lower()}),
            published=posted.isoformat() if posted else None, more_url=more,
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


def parse_inzerko(html: str) -> tuple[dict, str, str | None]:
    """(поля «назва: значення», опис, фото) зі сторінки inzerko.cz/show/… (?locale=ru)."""
    soup = BeautifulSoup(html, "html.parser")
    fields = {}
    for label in soup.select("li span.text-gray-500"):
        key = label.get_text(" ", strip=True).rstrip(":").strip()
        value = label.find_next_sibling("span")
        if key and value:
            fields[key] = value.get_text(" ", strip=True)
    text = soup.get_text("\n", strip=True)
    m = re.search(r"Тип объявления:\s*\n?\s*([^\n]+)", text)
    if m:
        fields.setdefault("Тип объявления", m.group(1).strip())
    desc = ""
    head = next((h for h in soup.select("h2") if "Описание" in h.get_text()), None)
    if head:
        block = head.find_next_sibling()
        desc = block.get_text("\n", strip=True) if block else ""
    image = soup.select_one('meta[property="og:image"]')
    return fields, desc, image.get("content") if image else None


def _kc(value: str | None) -> int | None:
    digits = re.sub(r"[^0-9]", "", value or "")
    return int(digits) if digits and 500 <= int(digits) <= 200000 else None


def detail(l: Listing) -> Listing:
    """Анонс у каналі урізаний: якщо є посилання на повне оголошення, беремо текст і поля звідти."""
    if not l.more_url:
        return l
    url = l.more_url.split("?")[0] + "?locale=ru"
    try:
        r = http.request("GET", url)
        if r.status_code in (404, 410):
            l.warnings.append("повне оголошення на inzerko.cz уже зняте")
            return l
        r.raise_for_status()
        fields, desc, image = parse_inzerko(r.text)
    except Exception as e:  # noqa: BLE001 — анонс у каналі все одно лишається
        print(f"inzerko {url}: {e}")
        l.warnings.append("не вдалося відкрити повне оголошення — оцінка за коротким анонсом")
        return l
    http.polite_pause(0.3)
    if not desc and not fields:
        return l
    facts = "\n".join(f"{k}: {v}" for k, v in fields.items() if k in INZERKO_FIELDS)
    l.description = "\n".join(x for x in (desc or l.description, facts) if x)
    l.signals["full_text"] = url.split("?")[0]
    rent = _kc(fields.get("Стоимость"))
    if rent:
        l.rent = rent
    l.deposit = _kc(fields.get("Залог")) or l.deposit
    try:
        area = float(re.sub(r"[^0-9.,]", "", fields.get("Площадь", "")).replace(",", ".") or 0)
        l.area = area or l.area
    except ValueError:
        pass
    kind = fields.get("Тип жилья", "").lower()
    if "комнат" in kind:
        l.is_room, l.disposition = True, "pokoj"
    elif not l.disposition:
        l.disposition = tp.disposition_from_text(l.title + " " + l.description)
    furn = fields.get("Мебель", "").lower()
    l.furnished = {"да": "yes", "частично": "partial", "нет": "no"}.get(furn, l.furnished)
    landlord = fields.get("Арендодатель", "").lower()
    if landlord.startswith("частн"):
        l.agency = False if l.agency is None else l.agency
    elif landlord:
        l.agency = True
    if fields.get("Адрес") and not l.quarter:
        l.quarter = fields["Адрес"]
    l.image = l.image or image
    return l

"""Надсилання в Telegram: фото квартири, під ним рейтинг, характеристики, телефон і кнопка-посилання."""
from __future__ import annotations

import html
import json
import os
import time
from datetime import date, datetime, timedelta, timezone

from . import http
from .models import Listing

try:
    from zoneinfo import ZoneInfo
    PRAGUE = ZoneInfo("Europe/Prague")
except Exception:  # noqa: BLE001 — без бази часових поясів беремо зимовий час
    PRAGUE = timezone(timedelta(hours=1))

SOURCE_NAMES = {
    "sreality": "Sreality", "bezrealitky": "Bezrealitky", "ulovdomov": "UlovDomov", "bazos": "Bazoš",
}
# де шукати телефон, якщо сайт його ховає
PHONE_HINT = {
    "sreality": "на сайті — кнопка «Zobrazit telefon»",
    "bezrealitky": "на сайті — кнопка «Zobrazit kontakt» (потрібен Premium)",
    "ulovdomov": "на сайті — кнопка «Zobrazit telefon»",
    "bazos": "на сайті — «Zobrazit telefon» під оголошенням",
}
YES_Q = {"yes": "✅", "unknown": "❓"}
TWO_Q = {"yes": "✅ так", "likely": "🟢 схоже, так", "unknown": "❓", "doubtful": "🟠 сумнівно",
         "negotiate": "🟠 треба домовлятися"}
FURN = {"yes": "так", "partial": "частково", "no": "ні", None: "не вказано"}
CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096


def _fmt(n: int | None) -> str:
    return f"{n:,}".replace(",", " ") if n is not None else "?"


def _date(d: str) -> str:
    return f"{d[8:10]}.{d[5:7]}.{d[:4]}" if len(d) >= 10 else d


def ago(published: str | None, now: datetime | None = None) -> str:
    """«опубліковано 3 год тому» / «вчора» / «12 дн. тому». Порожньо, якщо дата невідома."""
    if not published:
        return ""
    now = now or datetime.now(timezone.utc)
    try:
        if len(published) <= 10:  # лише дата
            days = (now.date() - date.fromisoformat(published)).days
            return "опубліковано " + ("сьогодні" if days <= 0 else "вчора" if days == 1 else f"{days} дн. тому")
        when = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if when.tzinfo is None:  # сайти без поясу пишуть празький час
        when = when.replace(tzinfo=PRAGUE)
    hours = (now - when).total_seconds() / 3600
    if hours < 1:
        return "опубліковано щойно"
    if hours < 24:
        return f"опубліковано {int(hours)} год тому"
    return f"опубліковано {int(hours // 24)} дн. тому"


def format_listing(l: Listing, description_chars: int = 200, limit: int = TEXT_LIMIT) -> str:
    e = html.escape
    sig = l.signals
    medal = "🔥" if l.score >= 80 else "🏠" if l.score >= 65 else "🔹"
    kind = l.disposition or ("кімната" if l.is_room else "житло")
    if kind == "pokoj":
        kind = "кімната"
    head = " · ".join(x for x in [kind, f"{int(l.area)} m²" if l.area else "", sig.get("place", "")] if x)
    owner = "власник" if l.agency is False else "агентство (комісія)" if l.agency else "невідомо"

    if l.phone:
        phone = f"📞 <b>{e(l.phone)}</b>"
    elif l.contact:
        phone = f"📞 {e(l.contact)}"
    elif l.source.startswith("tg:"):
        phone = "📞 у пості не вказано — напишіть автору в коментарях / каналу"
    else:
        phone = f"📞 {PHONE_HINT.get(l.source, 'на сайті')}"

    lines = [
        f"{medal} <b>Рейтинг {l.score}/100</b>",
        f"<b>{e(head)}</b>",
        "",
        f"💰 <b>~{_fmt(l.total)} Kč/міс разом</b>",
        f"     {e(l.total_note)}",
    ]
    if sig.get("move_in"):
        extra = " + комісія" if (l.agency or l.commission) else ""
        lines.append(f"💸 При заїзді: ~{_fmt(sig['move_in'])} Kč (1-й місяць + застава{extra})")
    lines += [
        f"🔐 Застава: {e(sig.get('deposit', 'не вказано'))}",
        f"🛋 Меблі: {FURN.get(l.furnished, 'не вказано')}",
        f"📝 Прописка: {YES_Q[sig.get('registration', 'unknown')]}   👥 Вдвох: {TWO_Q[sig.get('two', 'unknown')]}",
    ]
    if sig.get("two") == "yes" and sig.get("two_why"):
        lines.append(f"     {e(sig['two_why'])}")
    if l.available_from:
        if l.available_from <= date.today().isoformat():
            lines.append("📅 Вільна вже зараз")
        else:
            lines.append(f"📅 Вільна з {_date(l.available_from)}")
    fresh = ago(l.published)
    if fresh:
        lines.append(f"🕒 {fresh}")
    lines.append(f"👤 {owner} · {e(SOURCE_NAMES.get(l.source, l.source))}")
    lines.append(phone)

    # відмінності з копій — першими, щоб не обрізались у підписі до фото
    warns = list(sig.get("copy_notes") or []) + list(l.warnings)
    if l.source == "bazos":
        warns.append("Bazoš: перевір власника, без передоплат до перегляду")
    if "unknown" in (sig.get("registration", "unknown"), sig.get("two", "unknown")):
        warns.append("❓ = не згадано в оголошенні — спитай першим ділом")
    tail = [f"⚠️ {e(w)}" for w in warns]

    desc = " ".join((l.description or "").split())
    if description_chars and desc:
        snippet = desc[:description_chars] + ("…" if len(desc) > description_chars else "")
        tail.append(f"\n<i>{e(snippet)}</i>")

    text = "\n".join(lines + tail)
    # підрізаємо, щоб влізти в ліміт Telegram (підпис до фото — 1024 символи)
    while len(text) > limit and tail:
        tail.pop()
        text = "\n".join(lines + tail)
    return text[:limit]


def _keyboard(l: Listing) -> dict:
    return {"inline_keyboard": [[{"text": "🔗 Відкрити оголошення", "url": l.url}]]}


def _post(method: str, payload: dict, file_path: str | None = None) -> bool:
    return _call(method, payload, file_path) is not None


def _call(method: str, payload: dict, file_path: str | None = None, files: dict | None = None):
    """Запит у Telegram; повертає result або None. При 429 чекає стільки, скільки просить Telegram."""
    url = f"https://api.telegram.org/bot{os.getenv('TELEGRAM_BOT_TOKEN')}/{method}"
    for attempt in range(4):
        try:
            if files:
                r = http.session.post(url, data=payload, files=files, timeout=60)
            elif file_path:
                with open(file_path, "rb") as f:
                    r = http.session.post(url, data=payload, files={"document": f}, timeout=60)
            else:
                r = http.session.post(url, json=payload, timeout=25)
        except Exception as e:  # noqa: BLE001 — не друкуємо URL: у ньому токен
            print(f"Telegram {method}: мережева помилка {type(e).__name__}")
            return None  # могло й дійти — не повторюємо наосліп
        if r.status_code == 429 and attempt < 3:
            try:
                wait = int(r.json()["parameters"]["retry_after"])
            except (ValueError, KeyError, TypeError):
                wait = 30
            time.sleep(min(wait, 90) + 1)
            continue
        if not r.ok:
            print(f"Telegram {method} error {r.status_code}: {r.text[:300]}")
            LAST_ERROR["text"] = r.text[:300]
            return None
        try:
            return r.json().get("result", True)
        except ValueError:
            return True
    return None


LAST_ERROR = {"text": ""}  # текст останньої відмови Telegram


def configured() -> bool:
    return _configured()


def send_document(path: str, caption: str) -> bool:
    if not _configured():
        return False
    return _post("sendDocument", {"chat_id": os.getenv("TELEGRAM_CHAT_ID"), "caption": caption[:CAPTION_LIMIT]}, path)


def _configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))


def send(text: str) -> bool:
    if not _configured():
        print("--- (Telegram не налаштовано, друкую) ---\n" + text + "\n")
        return False
    return _post("sendMessage", {"chat_id": os.getenv("TELEGRAM_CHAT_ID"), "text": text,
                                 "parse_mode": "HTML", "disable_web_page_preview": True})


def send_listing(l: Listing, with_photo: bool = True, description_chars: int = 200) -> bool:
    chat = os.getenv("TELEGRAM_CHAT_ID")
    if not _configured():
        print("--- (Telegram не налаштовано, друкую) ---")
        if with_photo and l.image:
            print(f"[фото: {l.image}]")
        print(format_listing(l, description_chars) + f"\n[кнопка: {l.url}]\n")
        return False
    if with_photo and l.image:
        caption = format_listing(l, description_chars, CAPTION_LIMIT)
        res = _call("sendPhoto", {"chat_id": chat, "photo": l.image, "caption": caption,
                                  "parse_mode": "HTML", "reply_markup": _keyboard(l)})
        if res is None:  # Telegram не зміг завантажити фото за посиланням — пробуємо самі й надсилаємо файлом
            res = _upload_photo(chat, l, caption)
        if res is not None:
            return _sent(res, True)
        # фото так і не вийшло — шлемо текстом
    res = _call("sendMessage", {"chat_id": chat, "text": format_listing(l, description_chars),
                                "parse_mode": "HTML", "disable_web_page_preview": True,
                                "reply_markup": _keyboard(l)})
    return _sent(res, False) if res is not None else False


PHOTO_MAX_BYTES = 10 * 1024 * 1024  # ліміт Telegram на фото


def _upload_photo(chat: str, l: Listing, caption: str):
    """Завантажує фото сами і шле його файлом. None, якщо не вийшло."""
    try:
        r = http.request("GET", l.image, retries=1, headers={"Referer": l.url})
    except Exception as e:  # noqa: BLE001
        print(f"фото не завантажилось: {type(e).__name__}")
        return None
    kind = r.headers.get("content-type", "")
    if not r.ok or not kind.startswith("image/") or not r.content or len(r.content) > PHOTO_MAX_BYTES:
        print(f"фото не завантажилось: HTTP {r.status_code} {kind}")
        return None
    payload = {"chat_id": chat, "caption": caption, "parse_mode": "HTML",
               "reply_markup": json.dumps(_keyboard(l), ensure_ascii=False)}
    ext = "png" if "png" in kind else "webp" if "webp" in kind else "jpg"
    return _call("sendPhoto", payload, files={"photo": (f"photo.{ext}", r.content, kind)})


def _sent(res, photo: bool) -> dict:
    """Що запамʼятати про надіслане, щоб потім відредагувати (наприклад, коли оголошення знімуть)."""
    msg_id = res.get("message_id") if isinstance(res, dict) else None
    return {"msg": msg_id, "photo": photo}


REMOVED_BANNER = "❌ <b>БІЛЬШЕ НЕМАЄ НА САЙТІ</b>: {why} (бот перевірив {when})\n\n"


def mark_removed(l: Listing, sent: dict, when: str, why: str = "знято", description_chars: int = 200) -> bool:
    """Редагує вже надіслане повідомлення: зверху позначка «знято», решта як була."""
    if not _configured() or not sent.get("msg"):
        return False
    banner = REMOVED_BANNER.format(why=html.escape(why), when=html.escape(when))
    limit = CAPTION_LIMIT if sent.get("photo") else TEXT_LIMIT
    body = banner + format_listing(l, description_chars, limit - len(banner))
    payload = {"chat_id": os.getenv("TELEGRAM_CHAT_ID"), "message_id": sent["msg"], "parse_mode": "HTML",
               "reply_markup": _keyboard(l)}
    LAST_ERROR["text"] = ""
    if sent.get("photo"):
        res = _call("editMessageCaption", {**payload, "caption": body})
    else:
        res = _call("editMessageText", {**payload, "text": body, "disable_web_page_preview": True})
    # «не змінено» / «повідомлення не знайдено» — більше нічого робити не треба
    gone = any(x in LAST_ERROR["text"] for x in ("message is not modified", "message to edit not found"))
    return res is not None or gone

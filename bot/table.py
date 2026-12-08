"""Накопичувальна Excel-таблиця: усі прохідні оголошення (і надіслані, і ні) та спірні відсіяні.

Дані живуть у state["catalog"], файл щоразу збирається з них наново.
"""
from __future__ import annotations

import os
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config as config_mod, dedupe
from .models import Listing

KEEP_DAYS = 14
DESC_CHARS = 1000
TEXT_CHARS = 3000  # довший текст зберігаємо лише для пошуку копій

STATUS = {"removed": "❌ знято з сайту", "sent": "надіслано в TG", "queued": "у черзі в TG", "table": "лише в таблиці", "rejected": "відсіяно"}
TWO = {"yes": "так", "likely": "схоже, так", "unknown": "невідомо", "doubtful": "сумнівно",
       "negotiate": "домовлятися", "no": "ні"}
# відсіяні з цими причинами не варто навіть передивлятися
HOPELESS = ("лише для жінки", "шукаю", "не здають іноземцям", "без можливості прописки",
            "потрібен trvalý pobyt", "тип ")

# (заголовок, ключ, ширина)
COLUMNS = [
    ("Знайдено", "found", 16), ("Статус", "status", 16), ("Причина відсіву", "reject", 30), ("Бал", "score", 6),
    ("Увага з копій", "copy_notes", 45),
    ("Разом Kč/міс", "total", 13), ("При заїзді Kč", "move_in", 13), ("Тип", "kind", 12), ("m²", "area", 6),
    ("Район", "place", 26), ("Вдвох", "two", 13), ("Чому «вдвох»", "two_why", 40), ("Прописка", "registration", 11),
    ("Меблі", "furnished", 11), ("Вільна з", "available", 12), ("Опубліковано", "published", 12), ("Хто здає", "owner", 11), ("Джерело", "source", 16),
    ("Контакт", "contact", 18), ("Оголошення", "url", 13), ("Фото", "image", 8), ("Попередження", "warnings", 50),
    ("Опис", "description", 80), ("Копії тієї самої квартири", "copies", 70),
]
WRAP = {"reject", "two_why", "warnings", "description", "place", "copy_notes", "copies"}


def row(l: Listing, status: str, found: str, now: float) -> dict:
    sig = l.signals
    return {
        "ts": now, "found": found, "status": status, "reject": l.reject or "",
        "score": l.score if not l.reject or l.score else None, "total": l.total,
        "move_in": sig.get("move_in"), "kind": "кімната" if l.is_room else l.disposition,
        "area": l.area, "place": sig.get("place") or " / ".join(x for x in (l.quarter, l.district) if x),
        "two": TWO.get(sig.get("two"), ""), "two_why": sig.get("two_why", ""),
        "registration": {"yes": "так", "unknown": "невідомо"}.get(sig.get("registration"), ""),
        "furnished": {"yes": "так", "partial": "частково", "no": "ні"}.get(l.furnished, "не вказано"),
        "available": l.available_from or "", "published": (l.published or "")[:10], "owner": {False: "власник", True: "агентство"}.get(l.agency, "невідомо"),
        "rent": l.rent, "commission": l.commission, "quarter": l.quarter,
        "text": (l.description or "")[:TEXT_CHARS],
        "source": l.source, "contact": l.phone or l.contact or "", "url": l.url, "image": l.image or "",
        "warnings": "; ".join(l.warnings), "description": " ".join((l.description or "").split())[:DESC_CHARS],
    }


def worth_a_look(l: Listing) -> bool:
    return not any(k in (l.reject or "") for k in HOPELESS)


# «майже прохідні» відсіяні, що йдуть на аркуш «Перевірити очима» (решту не показуємо)
_OVER_BUDGET = ("дорого",)
_SCORE_NEAR = ("поза критеріями", "агентство/комісія", "низький бал")
_LATE = ("вільна лише з",)


def near_miss(item: dict, cfg: dict | None = None) -> bool:
    """Чи показувати рядок: прохідні завжди, відсіяні — лише якщо майже пройшли (межі в config.notify)."""
    if item.get("status") != "rejected":
        return True
    cfg = cfg or config_mod.DEFAULTS
    b, s, n = cfg["budget"], cfg["search"], {**config_mod.DEFAULTS["notify"], **cfg["notify"]}
    reason = item.get("reject") or ""
    if any(k in reason for k in HOPELESS):
        return False
    if reason.startswith(_OVER_BUDGET):
        total = item.get("total")
        return total is not None and total <= b["exceptional_max_total"] + n["review_over_budget"]
    if reason.startswith(_SCORE_NEAR):
        score = item.get("score")
        return score is not None and score >= s["min_score"] - n["review_score_gap"]
    if reason.startswith(_LATE):
        try:
            limit = date.fromisoformat(s["move_in_latest"]) + timedelta(days=n["review_late_days"])
            return date.fromisoformat(item.get("available") or "") <= limit
        except ValueError:
            return False
    return False


def merged(catalog: dict, deadline: str = "", cfg: dict | None = None) -> list[dict]:
    """Один рядок на квартиру: копії згорнуті в головний; з відсіяних — лише майже прохідні."""
    groups = dedupe.group(catalog, deadline)
    out = []
    for head, g in groups.items():
        item = dict(catalog[head])
        if not near_miss(item, cfg):
            continue
        notes = [text for text, _serious in g["notes"]]
        notes += [dedupe.maybe_note(catalog[k]) for k in g["maybe"]]
        item["copy_notes"] = "\n".join(notes)
        item["copies"] = "\n".join(f"{dedupe.source_name(catalog[c]['source'])}: {catalog[c]['url']}"
                                   for c in g["copies"])
        out.append(item)
    return out


def visible(item: dict, cfg: dict | None = None) -> bool:
    return near_miss(item, cfg)


def old_review_count(catalog: dict, deadline: str = "") -> int:
    """Скільки рядків було б на «Перевірити очима» за старим правилом (усе, крім HOPELESS) — для порівняння."""
    return sum(catalog[h]["status"] == "rejected" and not any(k in catalog[h]["reject"] for k in HOPELESS)
               for h in dedupe.group(catalog, deadline))


def prune(catalog: dict, now: float) -> dict:
    return {k: v for k, v in catalog.items() if v["ts"] >= now - KEEP_DAYS * 86400}


def _sheet(ws, rows: list[dict]) -> None:
    ws.append([c[0] for c in COLUMNS])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for r, item in enumerate(rows, 2):
        for c, (_, key, _w) in enumerate(COLUMNS, 1):
            value = STATUS.get(item.get(key), item.get(key)) if key == "status" else item.get(key)
            cell = ws.cell(row=r, column=c)
            cell.alignment = Alignment(vertical="top", wrap_text=key in WRAP)
            if key in ("url", "image"):
                if str(value or "").startswith(("https://", "http://")):
                    cell.value = "відкрити" if key == "url" else "фото"
                    cell.hyperlink = value
                    cell.style = "Hyperlink"
                    cell.alignment = Alignment(vertical="top")
                continue
            if isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
                cell.data_type = "s"  # текст з чужих оголошень ніколи не виконується як формула
            else:
                cell.value = value
                if key in ("total", "move_in"):
                    cell.number_format = "#,##0"
        ws.row_dimensions[r].height = 60
    for c, (_, _k, width) in enumerate(COLUMNS, 1):
        ws.column_dimensions[get_column_letter(c)].width = width
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{max(len(rows) + 1, 2)}"


def write(rows: list[dict], directory: str, stamp: str) -> str:
    """rows — результат merged()."""
    items = sorted(rows, key=lambda x: -(x.get("score") or 0))
    wb = Workbook()
    ws = wb.active
    ws.title = "Прохідні"
    _sheet(ws, [x for x in items if x["status"] != "rejected"])
    _sheet(wb.create_sheet("Перевірити очима"), [x for x in items if x["status"] == "rejected"])
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, f"zhytlo-{stamp}.xlsx")
    wb.save(path)
    return path

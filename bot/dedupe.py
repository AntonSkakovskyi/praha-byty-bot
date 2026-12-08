"""Одна квартира під різними посиланнями.

Копії не викидаються: головний рядок отримує посилання на них і попередження про все,
що в копії сказано інакше (комісія, пізніший заїзд, короткий строк тощо). Групи щоразу
рахуються наново з усього каталогу, тому копії з різних запусків теж знаходяться.
"""
from __future__ import annotations

import re
from collections import Counter

from . import textparse as tp
from .locality import fold

SAME_TEXT = 0.8          # частка спільних п'ятірок слів, з якої тексти вважаємо одним оголошенням
NEARLY_IDENTICAL = 0.97  # тоді площа може відрізнятися (з балконом / без)
STATUS_RANK = {"sent": 0, "queued": 1, "table": 2, "rejected": 3, "removed": 4}
SOURCE_NAMES = {"sreality": "Sreality", "bezrealitky": "Bezrealitky", "ulovdomov": "UlovDomov", "bazos": "Bazoš"}
HARD = ("короткострокова", "без можливості прописки", "потрібен trvalý pobyt", "не здають іноземцям", "лише для", "шукаю")
_COMMISSION_WARNING = re.compile(r"(?:^|; )комісія ([\d ]+) Kč")


def source_name(source: str) -> str:
    return SOURCE_NAMES.get(source, source)


def _shingles(row: dict) -> frozenset:
    words = re.findall(r"\w+", fold(row.get("text") or row.get("description") or ""))
    return frozenset(" ".join(words[i:i + 5]) for i in range(len(words) - 4))


def _similarity(a: frozenset, b: frozenset) -> float:
    if min(len(a), len(b)) < 12:  # надто короткий текст ні про що не говорить
        return 0.0
    common = len(a & b)
    return common / (len(a) + len(b) - common)


def _area(row: dict) -> int | None:
    a = row.get("area")
    return int(a) if a and a >= 5 else None


def match(a: dict, b: dict, sa: frozenset, sb: frozenset) -> str:
    """'copy' — та сама квартира; 'maybe' — схоже, але не певно; '' — різні."""
    cross = a["source"] != b["source"]
    text = _similarity(sa, sb)
    ra, rb = a.get("rent"), b.get("rent")
    rent_equal = bool(ra and rb and abs(ra - rb) <= 0.01 * max(ra, rb))
    rent_close = not (ra and rb) or abs(ra - rb) <= 0.15 * max(ra, rb)
    x, y = _area(a), _area(b)
    gap = abs(x - y) if x and y else None
    if cross:
        if text >= SAME_TEXT and rent_close and (gap is None or gap <= 2):
            return "copy"
        if text >= NEARLY_IDENTICAL and rent_equal and gap <= 8:
            return "copy"
        # текст переписаний, але збігаються оренда, площа, квартал і тип
        quarter = fold(a.get("quarter") or "")
        if (rent_equal and gap is not None and gap <= 1 and quarter and quarter == fold(b.get("quarter") or "")
                and a.get("kind") == b.get("kind")):
            return "copy"
    elif text >= 0.9 and gap == 0 and rent_equal:
        return "copy"  # повторно викладене на тому ж сайті
    same_price = rent_equal or bool(a.get("total") and a.get("total") == b.get("total"))
    phone = a.get("contact")
    # частка коротшого тексту, що є в довшому: терпиміша до доданих абзаців
    inside = len(sa & sb) / min(len(sa), len(sb)) if min(len(sa), len(sb)) >= 12 else 0.0
    if same_price and (inside >= 0.85 or (inside >= 0.5 and phone and phone == b.get("contact"))):
        return "maybe"
    return ""


def _ru_date(d: str) -> str:
    return f"{d[8:10]}.{d[5:7]}.{d[:4]}"


def _commission(row: dict) -> int | None:
    if row.get("commission"):
        return row["commission"]
    m = _COMMISSION_WARNING.search(row.get("warnings") or "")  # рядки з попередньої версії
    return int(m.group(1).replace(" ", "")) if m else None


def _money(v: int) -> str:
    return f"{v:,}".replace(",", " ")


def differences(main: dict, copy: dict, deadline: str = "") -> list[tuple[str, bool]]:
    """Що в копії сказано гірше, ніж у головному оголошенні: (текст, чи це серйозно)."""
    out: list[tuple[str, bool]] = []
    where = f"копія на {source_name(copy['source'])}"
    reject = copy.get("reject") or ""
    if any(k in reject for k in HARD):
        out.append((f"{where}: {reject}", True))
    available = copy.get("available") or ""
    m = re.search(r"вільна лише з (\d{4}-\d\d-\d\d)", reject)
    available = m.group(1) if m else available
    if available > (main.get("available") or "") and available > (deadline or ""):
        out.append((f"{where}: вільна лише з {_ru_date(available)}", True))
    fee, own_fee = _commission(copy), _commission(main)
    if fee and not own_fee:
        note = f"{where}: комісія {_money(fee)} Kč"
        if main.get("owner") != "агентство" and main.get("move_in"):
            note += f", тоді при заїзді ~{_money(main['move_in'] + fee)} Kč"
        out.append((note, True))
    elif copy.get("owner") == "агентство" and main.get("owner") != "агентство":
        out.append((f"{where}: здає агентство", True))
    a, b = main.get("total"), copy.get("total")
    if a and b and abs(a - b) >= 700:
        out.append((f"{where}: ~{_money(b)} Kč/міс разом", False))
    return out


def group(catalog: dict, deadline: str = "") -> dict:
    """id головного -> {"copies": [id], "notes": [(текст, серйозно)], "maybe": [id]}.

    Кожну копію порівнюємо тільки з головним рядком, щоб схожість не «перетікала» ланцюжком.
    Головний: надісланий, далі в черзі, у таблиці, відсіяний; серед рівних — з вищим балом.
    """
    order = sorted(catalog, key=lambda k: (STATUS_RANK.get(catalog[k]["status"], 9),
                                           -(catalog[k].get("score") or 0), catalog[k].get("ts", 0), k))
    shingles = {k: _shingles(catalog[k]) for k in order}
    groups: dict = {}
    # щоб не порівнювати кожен з кожним: кандидати — головні зі спільним текстом або з того ж кварталу
    by_text: dict = {}
    by_quarter: dict = {}
    rank: dict = {}
    for key in order:
        row, maybe = catalog[key], []
        shared = Counter(head for s in shingles[key] for head in by_text.get(s, ()))
        candidates = {h for h, n in shared.items() if n >= 0.5 * min(len(shingles[h]), len(shingles[key]))}
        candidates.update(by_quarter.get(fold(row.get("quarter") or ""), ()))
        for head in sorted(candidates, key=rank.__getitem__):
            g = groups[head]
            verdict = match(catalog[head], row, shingles[head], shingles[key])
            if verdict == "copy":
                g["copies"].append(key)
                for note in differences(catalog[head], row, deadline):
                    if note not in g["notes"]:
                        g["notes"].append(note)
                break
            if verdict == "maybe":
                maybe.append(head)
        else:
            groups[key] = {"copies": [], "notes": [], "maybe": maybe}
            rank[key] = len(rank)
            for s in shingles[key]:
                by_text.setdefault(s, []).append(key)
            quarter = fold(row.get("quarter") or "")
            if quarter:
                by_quarter.setdefault(quarter, []).append(key)
    return groups


def maybe_note(row: dict) -> str:
    return f"можливо, та сама пропозиція: {row['url']}"


def heads(groups: dict) -> dict:
    """id будь-якого оголошення -> id головного в його групі."""
    out = {}
    for head, g in groups.items():
        out[head] = head
        out.update({c: head for c in g["copies"]})
    return out

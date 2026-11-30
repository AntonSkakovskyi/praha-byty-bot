"""Фільтрація та оцінка оголошень за шкалою з проєкту (0–100)."""
from __future__ import annotations

from . import locality, textparse as tp
from .models import Listing

ROOM_LIKE = {"pokoj"}


def _text(l: Listing) -> str:
    return " ".join([l.title or "", l.description or "", l.quarter or "", l.district or ""])


def enrich_from_text(l: Listing) -> None:
    """Добирає з тексту те, чого немає в структурованих полях."""
    text = _text(l)
    if not l.disposition:
        l.disposition = tp.disposition_from_text(text)
    if l.disposition == "pokoj" or tp.find(tp.ROOM_TXT, l.title):
        l.is_room = True
    if l.furnished is None:
        if tp.find(tp.FURN_PART, text):
            l.furnished = "partial"
        elif tp.find(tp.FURN_NO, text):
            l.furnished = "no"
        elif tp.find(tp.FURN_YES, text):
            l.furnished = "yes"
    if not l.all_inclusive and tp.find(tp.ALL_INCL, text):
        l.all_inclusive = True
    if l.energy_included is None and tp.find(tp.ENERGY_SEPARATE, text):
        l.energy_included = False
    prices = tp.parse_prices(l.description) if l.description else {}
    if l.fees is None and prices.get("fees"):
        l.fees = prices["fees"]
    if l.deposit is None and prices.get("deposit"):
        l.deposit = prices["deposit"]
    if l.commission is None and prices.get("commission"):
        l.commission = prices["commission"]
    if not l.phone:
        l.phone = tp.extract_phone(l.description) or tp.extract_phone(l.title)
    if l.agency is None and tp.find(tp.AGENCY_TXT, text):
        l.agency = True


def compute_total(l: Listing, cfg: dict) -> None:
    b = cfg["budget"]
    if l.rent is None:
        return
    parts = [f"оренда {l.rent:,}".replace(",", " ")]
    total = l.rent
    if l.all_inclusive:
        parts = [f"{l.rent:,} усе включено".replace(",", " ")]
    else:
        if l.fees is not None and l.fees > 0:
            total += l.fees
            parts.append(f"платежі {l.fees:,}".replace(",", " "))
        elif l.fees is None:
            if l.is_room:
                l.warnings.append("не ясно, чи комуналка включена — спитати")
            else:
                total += b["fees_estimate"]
                parts.append(f"платежі ~{b['fees_estimate']:,} (оцінка)".replace(",", " "))
        if l.energy_included is not True and not (l.is_room and l.fees is None):
            total += b["energy_estimate"]
            parts.append(f"енергії ~{b['energy_estimate']:,}".replace(",", " "))
    if b.get("internet_estimate"):
        total += b["internet_estimate"]
        parts.append(f"інтернет ~{b['internet_estimate']}")
    l.total = int(total)
    l.total_note = " + ".join(parts)


def score(l: Listing, cfg: dict) -> None:
    b, s = cfg["budget"], cfg["search"]
    text = _text(l)
    sig = l.signals

    # --- жорсткі відсіви ---
    if tp.find(tp.DEMAND, l.description or l.title):
        l.reject = "це запит «шукаю», а не пропозиція"
        return
    if tp.find(tp.SHORT_TERM, text):
        l.reject = "короткострокова оренда"
        return
    if tp.find(tp.FOREIGN_NO, text):
        l.reject = "не здають іноземцям"
        return
    folded = locality.fold(text)
    for word in s.get("exclude_words") or []:
        if word and locality.fold(word) in folded:
            l.reject = f"містить «{word}»"
            return
    if l.disposition and l.disposition not in s["dispositions"]:
        l.reject = f"тип {l.disposition} не цікавить"
        return
    if l.agency and not s.get("include_agencies"):
        l.reject = "агентство"
        return
    if l.rent is None:
        l.reject = "не вдалося визначити ціну"
        return
    if s.get("min_area") and l.area and l.area < s["min_area"]:
        l.reject = f"мала площа ({int(l.area)} m²)"
        return
    if s.get("furnished") == "required" and l.furnished in ("no", "partial"):
        l.reject = "не повністю вмебльована"
        return
    if s.get("furnished") == "partial_ok" and l.furnished == "no":
        l.reject = "без меблів"
        return

    if tp.find(tp.REG_NO, text):
        l.reject = "без можливості прописки"
        return
    sig["registration"] = "yes" if tp.find(tp.REG_YES, text) else "unknown"
    if s.get("registration") == "mentioned" and sig["registration"] != "yes":
        l.reject = "прописка не згадується"
        return

    if tp.find(tp.TWO_NO, text):
        l.reject = "лише для однієї особи / лише для жінки"
        return
    sig["two"] = "yes" if tp.find(tp.TWO_YES, text) else "unknown"
    if s.get("two_people") == "mentioned" and sig["two"] != "yes":
        l.reject = "не написано, що можна вдвох"
        return
    if l.is_room and sig["two"] == "unknown":
        l.warnings.append("кімната: уточнити, чи можна вдвох")

    if l.available_from and l.available_from > s["move_in_latest"]:
        l.reject = f"вільна лише з {l.available_from}"
        return

    compute_total(l, cfg)
    if l.total is None or l.total > b["exceptional_max_total"]:
        l.reject = f"дорого (~{l.total} Kč разом)"
        return

    name, dnum, loc_score, in_area = locality.detect(l.quarter, l.district, l.title, l.description[:400])
    if not name:
        l.reject = "не Прага / район невідомий"
        return
    for q in s.get("exclude_quarters") or []:
        if q and locality.fold(q) in locality.fold(name + " " + l.quarter):
            l.reject = f"квартал {q} у списку виключених"
            return
    if dnum is not None:
        in_area = dnum in s["districts"]
    # показуємо назву з діакритикою, якщо вона є в оголошенні
    sig["place"] = f"{l.quarter} (Praha {dnum})" if l.quarter and dnum and locality.fold(l.quarter) in locality.fold(name) else name

    # --- бали: кожна складова 0..1, множимо на вагу з конфігу ---
    if l.total <= b["ideal_total"]:
        f_price = 1.0
    elif l.total <= b["max_total"]:
        f_price = 0.83
    else:
        f_price = 0.17
        l.warnings.append(f"над бюджетом: ~{l.total:,} Kč".replace(",", " "))

    if l.agency is False and not l.commission:
        f_owner = 1.0
    elif l.agency is None and not l.commission:
        f_owner = 0.6
        l.warnings.append("не ясно, власник чи посередник")
    else:
        f_owner = 0.0
    if l.commission:
        l.warnings.append(f"комісія {l.commission:,} Kč".replace(",", " "))

    f_loc = loc_score / 20
    if not in_area:
        f_loc = min(f_loc, 0.3)
        l.warnings.append("район поза вашим списком")

    f_furn = {"yes": 1.0, "partial": 0.53, "no": 0.0}.get(l.furnished or "", 0.47)
    if l.furnished == "no":
        l.warnings.append("без меблів")

    if tp.find(tp.NO_DEPOSIT, text):
        f_dep, sig["deposit"] = 1.0, "без застави"
    elif tp.find(tp.DEPOSIT_INSTALLMENTS, text):
        f_dep, sig["deposit"] = 1.0, "можна частинами"
    elif l.deposit:
        ratio = l.deposit / max(l.rent, 1)
        f_dep = 0.8 if ratio <= 1.05 else 0.47 if ratio <= 2.05 else 0.2
        sig["deposit"] = f"{l.deposit:,} Kč (~{ratio:.1f} оренди)".replace(",", " ")
        if b.get("max_deposit_months") and ratio > b["max_deposit_months"] + 0.05:
            l.reject = f"застава {ratio:.1f} оренди — більше за ліміт"
            return
    else:
        f_dep, sig["deposit"] = 0.47, "не вказано"

    w = cfg["weights"]
    wsum = sum(w.values()) or 1
    raw = (w["price"] * f_price + w["owner"] * f_owner + w["location"] * f_loc
           + w["furniture"] * f_furn + w["deposit"] * f_dep)
    l.score = int(round(raw * 100 / wsum))

    # скільки треба заплатити при заїзді: перший місяць + застава + комісія
    paid_commission = l.commission or (l.rent if l.agency else 0)
    l.signals["move_in"] = l.total + (l.deposit or l.rent) + paid_commission
    l.signals["move_in_note"] = "застава не вказана, рахую 1 оренду" if not l.deposit else ""
    if l.agency and not l.commission:
        rent_txt = f"{l.rent:,}".replace(",", " ")
        l.warnings.append(f"агентство: комісія не вказана, зазвичай ~1 оренда ({rent_txt} Kč)")
    if b.get("max_move_in") and l.signals["move_in"] > b["max_move_in"]:
        l.reject = f"при заїзді ~{l.signals['move_in']} Kč — більше за ліміт"
        return

    exceptional = l.total > b["max_total"] or not in_area
    via_agency = bool(l.agency or l.commission)
    if exceptional and l.score < b["exceptional_min_score"]:
        l.reject = f"поза критеріями і не винятковий ({l.score} б.)"
    elif via_agency and l.score < s.get("agency_min_score", 65):
        l.reject = f"агентство/комісія, а варіант не винятковий ({l.score} б.)"
    elif l.score < s["min_score"]:
        l.reject = f"низький бал ({l.score})"


def analyze(l: Listing, cfg: dict) -> Listing:
    enrich_from_text(l)
    score(l, cfg)
    return l

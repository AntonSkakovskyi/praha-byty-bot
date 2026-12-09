"""Фільтрація та оцінка оголошень за шкалою з проєкту (0–100)."""
from __future__ import annotations

from datetime import date

from . import locality, textparse as tp
from .models import Listing

ROOM_LIKE = {"pokoj"}
# тут платежі — окреме структуроване поле, яке НЕ входить в оренду
SEPARATE_FEES_SOURCES = {"bezrealitky", "ulovdomov"}
BIG_ROOM_M2, SMALL_ROOM_M2 = 18, 14
BIG_FLAT_M2, SMALL_FLAT_M2 = 28, 22
STALE_DAYS = 183  # «вільна з» давніше за пів року і невідомо, коли опубліковано — оголошення, найімовірніше, висить забуте


def capacity(l: Listing, text: str) -> tuple[str, str]:
    """Чи підійде на двох: yes / likely / unknown / doubtful / negotiate / no + пояснення."""
    if tp.find(tp.FEMALE_ONLY, text):
        return "no", "лише для жінки"
    if l.signals.get("two_price"):
        cheaper, price = l.signals["two_price"]
        return "yes", f"в оголошенні кілька кімнат: на двох за {price} Kč (дешевша, {cheaper} Kč, — інша)"
    if tp.find(tp.BED_PLACE, text):
        return "doubtful", "здають ліжко / місце в спільній кімнаті — уточни, чи є два місця і яка ціна за двох"
    if tp.find(tp.ONE_OR_PAIR, text):
        return "yes", f"в оголошенні: «{tp.quote(tp.ONE_OR_PAIR, text)}»"
    two, one, bed2 = tp.find(tp.TWO_YES, text), tp.find(tp.ONE_ONLY, text), tp.find(tp.DOUBLE_BED, text)
    if two:
        said = f"«{tp.quote(tp.TWO_YES, text)}»"
        if one:
            return "likely", f"суперечливо: є і {said}, і «{tp.quote(tp.ONE_ONLY, text)}» — перепитай"
        return "yes", f"в оголошенні: {said}"
    if tp.find(tp.ONE_STRICT, text):
        return "no", f"лише для однієї особи («{tp.quote(tp.ONE_STRICT, text)}»)"

    area = None
    if l.is_room:
        area = tp.room_area(l.description or "") or tp.room_area(l.title or "")  # в заголовку буває інша цифра
        if area is None and l.area and l.area <= 30:  # більше — майже напевно площа всієї квартири
            area = int(l.area)
        big, small, what = BIG_ROOM_M2, SMALL_ROOM_M2, "кімната"
    else:
        area = int(l.area) if l.area else None
        big, small, what = BIG_FLAT_M2, SMALL_FLAT_M2, "житло"
    size = f"{what} {area} m²" if area else ""

    if one:
        big_word = l.is_room and not area and tp.find(tp.BIG_ROOM_WORD, text)
        if bed2 or (area and area >= big) or big_word:
            why = ("є двоспальне ліжко / два ліжка" if bed2 else size if area and area >= big
                   else f"кімнату описано як «{tp.quote(tp.BIG_ROOM_WORD, text)}»")
            return "negotiate", f"пише «на одного» або односпальне ліжко, але {why} — можна спробувати домовитися"
        return "no", "лише для однієї особи" + (f" ({size})" if size else "")
    if bed2:
        return "likely", "є двоспальне ліжко / два ліжка"
    if area and area < small:
        return "doubtful", f"{size} — для двох замало"
    if not l.is_room:
        if l.disposition.startswith(("2+", "3+")):
            return "likely", f"квартира {l.disposition}"
        if area and area >= big:
            return "likely", f"окреме житло {area} m²"
    return "unknown", (size + ", про двох нічого" if size else "площа кімнати невідома, про двох нічого")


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
    if not l.all_inclusive and tp.find(tp.ALL_INCL, tp.without_deposit_clauses(text)):
        l.all_inclusive = True
    if l.all_inclusive and tp.find(tp.FEES_ON_TOP, text):
        l.all_inclusive = False  # «+ poplatky …» прямо каже, що оренда не «з усім»
    if l.energy_included is None and tp.find(tp.ENERGY_SEPARATE, text):
        l.energy_included = False
    denied = tp.find(tp.COMMISSION_DENIED, text)
    clean = tp.strip_commission_denials(text)
    prices = tp.parse_prices(tp.strip_commission_denials(l.description)) if l.description else {}
    if l.fees is None and prices.get("fees"):
        l.fees = prices["fees"]
    if l.fees is None:
        stated = tp.amount(tp.FEES_STATED, l.description or "")
        if stated and 500 <= stated <= 12000:
            l.fees = stated
    if l.fees and l.fees != l.rent and tp.find(tp.FEES_INCL_ENERGY, l.description or ""):
        l.energy_included, l.all_inclusive = True, False
    if l.deposit is None and prices.get("deposit"):
        l.deposit = prices["deposit"]
    months, with_fees = tp.deposit_in_months(text)
    if l.deposit is None and months and l.rent:
        l.deposit = months * (l.rent + ((l.fees or 0) if with_fees else 0))
    if l.commission is None and prices.get("commission"):
        l.commission = prices["commission"]
    rents, phrase = tp.commission_in_rents(text)
    if rents and not l.commission:
        l.agency = True  # навіть якщо джерело вважає, що це власник
        if l.rent:
            l.commission = int(round(l.rent * rents))
            l.signals["commission_note"] = phrase
    if not l.phone:
        l.phone = tp.extract_phone(l.description) or tp.extract_phone(l.title)
    if l.agency is None and tp.find(tp.AGENCY_TXT, clean):
        l.agency = True
    if denied and not rents:
        l.signals["no_commission_said"] = True
    said = tp.available_from_text(l.description or "")
    # поле сайту буває давно застарілим (Sreality: 2023), а в тексті «Volné od 1. 2. 2027» — тоді віримо тексту
    if said and (not l.available_from or (l.available_from < date.today().isoformat() and said > l.available_from)):
        if l.available_from:
            l.signals["available_note"] = f"на сайті вказано {l.available_from}, у тексті — {said}"
        l.available_from = said
    if not l.area and not l.is_room:
        l.area = tp.flat_area(l.title) or tp.flat_area(l.description)
    if l.is_room and l.rent and "two_price" not in l.signals:
        price = tp.amount(tp.ROOM_FOR_TWO_PRICE, l.description or "")
        if price and l.rent < price <= l.rent * 1.8:
            l.signals["two_price"] = (l.rent, price)
            l.rent = price


def compute_total(l: Listing, cfg: dict) -> None:
    b = cfg["budget"]
    if l.rent is None:
        return
    parts = [f"оренда {l.rent:,}".replace(",", " ")]
    total = l.rent
    if l.all_inclusive and l.fees and l.source in SEPARATE_FEES_SOURCES:
        total += l.fees
        parts.append(f"платежі {l.fees:,}".replace(",", " "))
        l.warnings.append("у тексті «все включено» — уточни, чи це вже повна сума")
    elif l.all_inclusive:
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
    per_person = tp.amount(tp.PRICE_PER_PERSON_FOR_TWO, l.description or "")
    surcharge = tp.amount(tp.SECOND_SURCHARGE, l.description or "")
    if per_person and 3000 <= per_person <= 30000:
        total, parts = 2 * per_person, [f"2 особи × {per_person:,}".replace(",", " ")]
    elif surcharge and 200 <= surcharge <= 8000:
        total += surcharge
        parts.append(f"за другу особу {surcharge:,}".replace(",", " "))
    else:
        fee_pp = tp.amount(tp.FEES_PER_PERSON, l.description or "")
        if fee_pp:
            l.warnings.append(f"платежі вказані за особу ({fee_pp:,} Kč) — для двох сума може бути більшою".replace(",", " "))
    l.total = int(total)
    l.total_note = " + ".join(parts)


def score(l: Listing, cfg: dict) -> None:
    b, s = cfg["budget"], cfg["search"]
    text = _text(l)
    sig = l.signals
    for field in ("rent", "fees", "deposit", "commission"):  # деякі API віддають 10500.0
        v = getattr(l, field)
        if v is not None:
            setattr(l, field, int(v))

    # --- жорсткі відсіви ---
    if tp.find(tp.DEMAND, l.description or l.title):
        l.reject = "це запит «шукаю», а не пропозиція"
        return
    short = tp.short_term_phrase(text)
    if short:
        l.reject = f"короткострокова оренда («{short}»)"
        return
    if tp.find(tp.CAMP, text):
        l.reject = "кемпінг / табір"
        return
    if tp.find(tp.HOUSING_CONTEST, text):
        l.reject = "міський конкурс на житло"
        return
    if tp.find(tp.STUDENTS_ONLY, text):
        l.reject = "лише для студентів"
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

    reg_text = "\n".join([l.title or "", l.description or ""])
    reg, reg_phrase = tp.registration(reg_text)
    if reg == "no":
        l.reject = "без можливості прописки"
        sig["registration_phrase"] = reg_phrase
        return
    if s.get("reject_requires_permanent_residence", True):
        need = tp.requires_permanent_residence(reg_text)
        if need:
            l.reject = "потрібен trvalý pobyt v ČR"
            sig["registration_phrase"] = need
            return
    sig["registration"], sig["registration_phrase"] = reg, reg_phrase
    if s.get("registration") == "mentioned" and sig["registration"] != "yes":
        l.reject = "прописка не згадується"
        return

    two, two_why = capacity(l, text)
    sig["two"], sig["two_why"] = two, two_why
    if two == "no":
        l.reject = two_why
        return
    if s.get("two_people") == "mentioned" and two != "yes":
        l.reject = "не написано, що можна вдвох"
        return

    if l.available_from and l.available_from > s["move_in_latest"]:
        l.reject = f"вільна лише з {l.available_from}"
        return
    if l.available_from and not l.published:
        try:
            stale = (date.today() - date.fromisoformat(l.available_from[:10])).days > STALE_DAYS
        except ValueError:
            stale = False
        if stale:
            l.reject = f"можливо, неактуальне (вільна з {l.available_from}, дата публікації невідома)"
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

    tenant_free = bool(sig.get("no_commission_said") or sig.get("tenant_no_commission"))
    if l.agency is False and not l.commission:
        f_owner = 1.0
    elif l.agency is None and not l.commission:
        f_owner = 0.6
        l.warnings.append("не ясно, власник чи посередник")
    elif l.agency and not l.commission and tenant_free:
        # посередник, але орендар комісію не платить: карається комісія, а не посередник (рішення 05.12)
        f_owner = 0.5
    else:
        f_owner = 0.0
    if l.commission:
        said = sig.get("commission_note")
        note = f" (порахована з тексту: «{said}»)" if said else ""
        l.warnings.append(f"комісія {l.commission:,} Kč".replace(",", " ") + note)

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
    base = int(round(raw * 100 / wsum))
    sig["breakdown"] = {
        k: round(w[k] * f * 100 / wsum, 1) for k, f in
        (("price", f_price), ("owner", f_owner), ("location", f_loc), ("furniture", f_furn), ("deposit", f_dep))
    }
    penalties = []
    pen = cfg["two_penalty"]
    hotel = tp.find(tp.HOTEL, text)  # «квартира» в готелі — по суті кімната
    key = sig["two"] if sig["two"] != "unknown" else ("unknown_room" if l.is_room or hotel else "unknown_flat")
    if pen.get(key):
        penalties.append((pen[key], f"вдвох: {sig['two_why']}"))

    deadline = s.get("move_in_deadline")
    if deadline and l.available_from and l.available_from > deadline:
        gap = (date.fromisoformat(l.available_from) - date.fromisoformat(deadline)).days
        penalties.append((s.get("late_move_penalty", 0),
                          f"вільна на {gap} дн. пізніше, ніж треба виїхати ({deadline[8:10]}.{deadline[5:7]})"))
    if l.available_from:
        try:
            if (date.today() - date.fromisoformat(l.available_from)).days > 60:
                l.warnings.append("дата заїзду давно минула — перепитай, чи оголошення актуальне")
        except ValueError:
            pass
    if tp.find(tp.PREFER_LOCALS, text):
        l.warnings.append("пишуть, що віддають перевагу чехам / словакам")
    if hotel:
        l.warnings.append("схоже на готель / гуртожиток — перевір умови, договір і прописку")

    sig["penalties"] = penalties
    for points, why in penalties:
        l.warnings.append(f"−{points} б.: {why}" if points else why)
    l.score = max(0, base - sum(x for x, _ in penalties))

    # скільки треба заплатити при заїзді: перший місяць + застава + комісія
    no_commission = tenant_free
    paid_commission = l.commission or (l.rent if l.agency and not no_commission else 0)
    l.signals["move_in"] = l.total + (l.deposit or l.rent) + paid_commission
    l.signals["move_in_note"] = "застава не вказана, рахую 1 оренду" if not l.deposit else ""
    if l.agency and not l.commission and no_commission:
        l.warnings.append("агентство, але без комісії для орендаря — перепитай; у суму при заїзді комісію не включено")
    elif l.agency and not l.commission:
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

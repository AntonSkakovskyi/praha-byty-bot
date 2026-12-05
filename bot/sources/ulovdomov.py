"""UlovDomov.cz — лише оголошення без комісії."""
from __future__ import annotations

import json
import re

from .. import http, textparse as tp
from ..models import Listing

API = "https://ud.api.ulovdomov.cz/v1/offer/find"
PRAGUE_BOUNDS = {"northEast": {"lat": 50.177403, "lng": 14.706788},
                 "southWest": {"lat": 49.941978, "lng": 14.224435}}
NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def _disp(d: str) -> str:
    m = re.match(r"^(one|two|three|four|five|six)Plus(Kk|One)$", d or "")
    if m:
        return f"{NUM[m.group(1)]}+{'kk' if m.group(2) == 'Kk' else '1'}"
    return {"atypical": "atypický", "room": "pokoj", "garsoniera": "garsoniéra"}.get(d or "", d or "")


def _param(p):
    if not p:
        return ""
    if isinstance(p.get("options"), list):
        return ", ".join(o.get("title", "") for o in p["options"])
    return p.get("value") or ""


def _params(raw) -> dict:
    """Параметри оголошення як {назва: значення}. Сайт віддає список [{name, value}], раніше був словник."""
    if isinstance(raw, list):
        return {p["name"]: p.get("value") for p in raw if isinstance(p, dict) and p.get("name")}
    if isinstance(raw, dict):
        return {k: _param(v) if isinstance(v, dict) else v for k, v in raw.items()}
    return {}


def _money(v) -> int | None:
    if isinstance(v, dict):
        v = v.get("value")
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def _furnished(v) -> str | None:
    s = str(v or "").lower()
    if not s:
        return None
    if "partial" in s or "část" in s:
        return "partial"
    if s.startswith(("yes", "ano", "zaří", "vybav")):
        return "yes"
    if s.startswith(("no", "ne")):
        return "no"
    return None


def _find(property_type: str, max_total: int) -> list[Listing]:
    out = []
    for page in range(1, 21):
        r = http.request(
            "POST", f"{API}?page={page}&perPage=100&sorting=latest",
            headers={"content-type": "application/json", "origin": "https://www.ulovdomov.cz"},
            json={"offerType": "rent", "propertyType": property_type, "bounds": PRAGUE_BOUNDS},
        )
        r.raise_for_status()
        j = r.json()
        offers = (j.get("data") or {}).get("offers") or []
        for o in offers:
            if (o.get("village") or {}).get("title") != "Praha":
                continue
            with_commission = not o.get("isNoCommission")  # з комісією = агентство
            price = (o.get("rentalPrice") or {}).get("value")
            if not price or price > max_total:
                continue
            disp = "pokoj" if property_type == "room" else _disp(o.get("disposition"))
            fee = (o.get("monthlyFeePrice") or {}).get("value")
            item = Listing(
                id=f"ulovdomov:{o['id']}", source="ulovdomov", url=o.get("absoluteUrl", ""),
                title=o.get("title", ""), disposition=disp, rent=int(price),
                fees=int(fee) if fee is not None else None, agency=with_commission,
                quarter=(o.get("villagePart") or {}).get("title", ""), is_room=property_type == "room",
                published=o.get("published") or None,
            )
            if o.get("isNoCommission"):
                item.signals["tenant_no_commission"] = True  # навіть якщо здає фірма, орендар комісію не платить
            out.append(item)
        if page >= ((j.get("extraData") or {}).get("totalPages") or 1) or not offers:
            break
        http.polite_pause()
    return out


def fetch(max_total: int) -> list[Listing]:
    items = _find("flat", max_total)
    try:
        items += _find("room", max_total)
    except Exception as e:  # noqa: BLE001 — кімнат може не бути в API
        print(f"ulovdomov rooms skipped: {e}")
    return items


def detail(l: Listing) -> Listing | None:
    r = http.request("GET", l.url)
    if r.status_code in (404, 410):
        return None
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
    o = m and (((json.loads(m.group(1)).get("props") or {}).get("pageProps") or {}).get("offer") or {}).get("data")
    if not o:
        return l
    if o.get("status") and o["status"] != "ACTIVE":
        return None
    return parse_offer(l, o)


def parse_offer(l: Listing, o: dict) -> Listing:
    """Дані зі сторінки оголошення (pageProps.offer.data)."""
    p = _params(o.get("parameters"))
    owner = o.get("owner") if isinstance(o.get("owner"), dict) else {}
    l.description = (o.get("description") or "") + "\n" + (o.get("priceNote") or "")
    fee = (o.get("monthlyFeePrice") or {}).get("value")
    if fee is not None:
        l.fees = int(fee)
    deposit = _money(o.get("depositPrice")) or _money(p.get("priceDeposit"))
    if deposit:
        l.deposit = deposit
    if p.get("priceCommission") is True:
        l.agency = True
        l.commission = _money(p.get("priceCommissionValue")) or l.commission
    # у owner.type буває назва фірми, яка здає й без комісії, тож сама назва ще не означає агентство
    company = str(owner.get("type") or "").strip()
    if company:
        if re.search(r"realit|\bRK\b", company, re.I):
            l.agency = True
        l.warnings.append(f"здає компанія «{company[:60]}» — уточни, чи є додаткові платежі за послуги")
    l.furnished = _furnished(p.get("furnished"))
    try:
        l.area = float(p.get("usableArea") or p.get("floorArea") or 0) or None
    except (TypeError, ValueError):
        pass
    photos = o.get("photos") or []
    if photos:
        l.image = photos[0].get("path") if isinstance(photos[0], dict) else photos[0]
    l.phone = tp.find_phone_in_json(owner or o.get("contact") or {}) or tp.extract_phone(str(p.get("contactPhone") or ""))
    l.published = o.get("publishedAt") or o.get("published") or l.published
    ready = str(p.get("readyDate") or o.get("availableFrom") or "")
    if re.match(r"\d{4}-\d{2}-\d{2}", ready):
        l.available_from = ready[:10]
    return l

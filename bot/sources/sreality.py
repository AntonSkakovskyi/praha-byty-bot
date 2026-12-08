"""Sreality.cz — приватні оголошення (без агентств). API v1, запасний варіант — v2."""
from __future__ import annotations

import re

from .. import http, textparse as tp
from ..models import Listing

V1 = "https://www.sreality.cz/api/v1/estates"
V2 = "https://www.sreality.cz/api/cs/v2/estates"
SUB = {2: "1+kk", 3: "1+1", 4: "2+kk", 5: "2+1", 47: "pokoj"}


def _disp(name: str) -> str:
    name = (name or "").strip()
    if name.lower() == "pokoj":
        return "pokoj"
    m = re.match(r"^(\d)\+(kk|1)$", name, re.I)
    return name.lower() if m else name.lower()


def _url(hash_id, disp: str) -> str:
    slug = disp.replace("+", "%2B") if disp != "pokoj" else "pokoj"
    return f"https://www.sreality.cz/detail/pronajem/byt/{slug}/praha/{hash_id}".replace("%2B", "+")


# без параметра розміру сервер картинок (sdn.cz) відповідає 401, і Telegram не може завантажити фото
IMAGE_PARAMS = "?fl=res,1200,1200,1|shr,,20|jpg,80"  # як у og:image сторінки оголошення


def image_url(u: str) -> str:
    u = ("https:" + u) if u.startswith("//") else u
    if "sdn.cz/" in u and "?" not in u:
        u += IMAGE_PARAMS
    return u


def _fees_from(text: str) -> int | None:
    if not text:
        return None
    p = tp.parse_prices("poplatky " + text)
    return p["fees"] or p["rent"] if (p["fees"] or p["rent"] or 0) < 10000 else None


def list_v1(max_rent: int) -> list[Listing]:
    out, offset = [], 0
    while True:
        url = (f"{V1}/search?category_main_cb=1&category_type_cb=2&locality_region_id=10"
               f"&price_to={max_rent}&limit=100&offset={offset}")
        data = http.get_json(url)
        results = data.get("results") or []
        for x in results:
            disp = _disp((x.get("category_sub_cb") or {}).get("name", ""))
            loc = x.get("locality") or {}
            out.append(Listing(
                id=f"sreality:{x['hash_id']}", source="sreality", url=_url(x["hash_id"], disp),
                title=x.get("advert_name", ""), disposition=disp,
                rent=x.get("price_summary_czk") or x.get("price_czk"),
                agency=bool(x.get("premise_id")),
                quarter=loc.get("citypart") or loc.get("ward") or "", district=loc.get("district") or "",
            ))
        total = (data.get("pagination") or {}).get("total", 0)
        offset += 100
        if not results or offset >= total or offset >= 3000:
            break
        http.polite_pause()
    return out


def detail_v1(l: Listing) -> Listing | None:
    sid = l.id.split(":", 1)[1]
    r = http.request("GET", f"{V1}/{sid}")
    if r.status_code in (404, 410):
        return None
    r.raise_for_status()
    d = (r.json() or {}).get("result") or {}
    if not d:
        return None
    l.agency = bool(d.get("premise") or d.get("premise_id"))
    l.description = d.get("advert_description") or ""
    fees_text = " ".join(str(x) for x in [d.get("cost_of_living"), d.get("price_note")] if x)
    l.description += ("\n" + fees_text) if fees_text else ""
    l.fees = _fees_from(fees_text)
    l.area = d.get("usable_area") or d.get("floor_area")
    l.commission = d.get("commission") or None
    if d.get("tenant_not_pay_commission"):
        l.signals["tenant_no_commission"] = True  # посередник є, але орендар комісію не платить
    furn = ((d.get("furnished") or {}).get("name") or "").lower()
    l.furnished = "yes" if furn.startswith("ano") else "partial" if "část" in furn else "no" if furn.startswith("ne") else None
    if d.get("ready_date"):
        l.available_from = str(d["ready_date"])[:10]
    imgs = d.get("advert_images") or []
    if imgs:
        first = imgs[0]
        u = first.get("url") or first.get("advert_image_sdn_url") if isinstance(first, dict) else first
        if u:
            l.image = image_url(str(u))
    l.published = str(d["since"])[:10] if d.get("since") else l.published
    # телефон: спершу контакт продавця (user.user_phones), потім будь-що в даних оголошення
    l.phone = (tp.find_phone_in_json((d.get("user") or {}).get("user_phones") or [])
               or tp.find_phone_in_json({k: v for k, v in d.items() if k != "advert_description"}))
    return l


# ---------- запасний варіант: API v2 ----------
def list_v2(max_rent: int) -> list[Listing]:
    out = []
    for page in range(1, 11):
        data = http.get_json(V2, params={
            "category_main_cb": 1, "category_type_cb": 2, "locality_region_id": 10,
            "category_sub_cb": "|".join(str(k) for k in SUB), "czk_price_summary_order2": f"0|{max_rent}",
            "per_page": 60, "page": page, "sort": 0,
        })
        estates = (data.get("_embedded") or {}).get("estates") or []
        for e in estates:
            name = e.get("name", "")
            disp = tp.disposition_from_text(name) or ("pokoj" if "pokoj" in name.lower() else "")
            price = (e.get("price_czk") or {}).get("value_raw") or e.get("price")
            out.append(Listing(
                id=f"sreality:{e['hash_id']}", source="sreality", url=_url(e["hash_id"], disp),
                title=name, disposition=disp, rent=int(price) if price else None,
                agency=bool((e.get("_embedded") or {}).get("company")),
                district=e.get("locality", ""), quarter=e.get("locality", ""),
            ))
        if not estates:
            break
        http.polite_pause()
    return out


def detail_v2(l: Listing) -> Listing | None:
    sid = l.id.split(":", 1)[1]
    r = http.request("GET", f"{V2}/{sid}")
    if r.status_code in (404, 410):
        return None
    r.raise_for_status()
    d = r.json()
    l.description = (d.get("text") or {}).get("value", "")
    for it in d.get("items", []):
        name = str(it.get("name", "")).lower()
        val = it.get("value")
        if isinstance(val, list):
            val = ", ".join(str(v.get("value", v)) if isinstance(v, dict) else str(v) for v in val)
        val = str(val or "")
        if "poplatky" in name or "náklady" in name or "poznámka k ceně" in name:
            l.description += "\n" + val
            l.fees = l.fees or _fees_from(val)
        elif "vybavení" in name:
            l.furnished = "yes" if val.lower() in ("ano", "true") else "partial" if "část" in val.lower() else "no" if val.lower() in ("ne", "false") else None
        elif "užitná" in name:
            try:
                l.area = float(re.sub(r"[^\d.]", "", val))
            except ValueError:
                pass
    emb = d.get("_embedded") or {}
    if (emb.get("seller") or {}).get("_embedded", {}).get("premise"):
        l.agency = True
    try:
        l.image = emb["images"][0]["_links"]["view"]["href"]
    except (KeyError, IndexError, TypeError):
        pass
    l.phone = tp.find_phone_in_json(emb)
    return l


_mode = {"v": "v1"}


def fetch(max_rent: int) -> list[Listing]:
    try:
        items = list_v1(max_rent)
        if items:
            _mode["v"] = "v1"
            return items
    except Exception as e:  # noqa: BLE001
        print(f"sreality v1 failed: {e}; trying v2")
    _mode["v"] = "v2"
    return list_v2(max_rent)


def detail(l: Listing) -> Listing | None:
    return detail_v1(l) if _mode["v"] == "v1" else detail_v2(l)

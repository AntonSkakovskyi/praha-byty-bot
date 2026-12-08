"""Bezrealitky.cz — GraphQL API (лише власники; маклерів позначаємо)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from .. import http
from ..models import Listing

API = "https://api.bezrealitky.cz/graphql/"
HEADERS = {
    "content-type": "application/json",
    "origin": "https://www.bezrealitky.cz",
    "referer": "https://www.bezrealitky.cz/",
}
PRAGUE_OSM = "R435514"
EUR_CZK = 25
AGENCY_IMPORTS = re.compile(r"_RK_|OHNEMAKLER")

DISP = {
    "DISP_1_KK": "1+kk", "DISP_1_1": "1+1", "DISP_2_KK": "2+kk", "DISP_2_1": "2+1",
    "DISP_3_KK": "3+kk", "DISP_3_1": "3+1", "DISP_4_KK": "4+kk", "DISP_4_1": "4+1",
    "GARSONIERA": "garsoniéra", "OSTATNI": "atypický", "UNDEFINED": "",
}

FIELDS = """id uri title type disposition surface price charges serviceCharges utilityCharges
  deposit fee currency address(locale:CS) street cityDistrict(locale:CS) equipped description
  serviceChargesNote utilityChargesNote availableFrom datePosted roommate reserved broker{id}
  publicImages(limit:1){url(filter:RECORD_MAIN)}"""

QUERY = (
    "query($o:Int,$p:Int){listAdverts(offerType:[PRONAJEM],estateType:[BYT],"
    f'regionOsmIds:["{PRAGUE_OSM}"],priceTo:$p,searchPriceWithCharges:true,includeImports:true,'
    "limit:100,offset:$o,order:TIMEORDER_DESC){totalCount list{" + FIELDS + "}}}"
)


def _gql(variables: dict) -> dict:
    r = http.request("POST", API, headers=HEADERS, json={"query": QUERY, "variables": variables})
    r.raise_for_status()
    j = r.json()
    if j.get("errors"):
        raise RuntimeError(f"bezrealitky: {j['errors'][0].get('message')}")
    return j["data"]["listAdverts"]


def _date(v) -> str | None:
    if not v:
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, tz=timezone.utc).strftime("%Y-%m-%d")
    return str(v)[:10]


def normalize(a: dict) -> Listing:
    rate = EUR_CZK if a.get("currency") == "EUR" else 1
    service = a.get("serviceCharges") or 0
    utility = a.get("utilityCharges") or 0
    fees = a.get("charges")
    if fees is None:
        fees = service + utility
    agency = bool((a.get("broker") or {}).get("id")) or bool(AGENCY_IMPORTS.search(a.get("type") or ""))
    disp = DISP.get(a.get("disposition") or "", (a.get("disposition") or "").lower())
    is_room = bool(a.get("roommate"))
    notes = " · ".join(x for x in [a.get("serviceChargesNote"), a.get("utilityChargesNote")] if x)
    equipped = a.get("equipped")
    return Listing(
        id=f"bezrealitky:{a['id']}", source="bezrealitky",
        url=f"https://www.bezrealitky.cz/nemovitosti-byty-domy/{a.get('uri')}",
        title=a.get("title") or f"Pronájem {disp} {a.get('surface') or ''} m²",
        disposition="pokoj" if is_room else disp, area=a.get("surface"),
        rent=round((a.get("price") or 0) * rate) or None,
        fees=round(fees * rate) if fees else None,  # 0 = власник не заповнив
        energy_included=True if utility > 0 else None,
        deposit=round((a.get("deposit") or 0) * rate) or None,
        commission=round((a.get("fee") or 0) * rate) or None,
        agency=agency,
        furnished={"VYBAVENY": "yes", "CASTECNE": "partial", "NEVYBAVENY": "no"}.get(equipped),
        available_from=_date(a.get("availableFrom")),
        quarter=(a.get("address") or "").split(" - ")[-1].strip(), district=a.get("cityDistrict") or "",
        description=(a.get("description") or "") + ("\n" + notes if notes else ""),
        is_room=is_room,
        image=((a.get("publicImages") or [{}])[0] or {}).get("url"),
        published=_datetime(a.get("datePosted")),
    )


def _datetime(v) -> str | None:
    """datePosted — unix time; повертаємо ISO з часовим поясом."""
    if isinstance(v, (int, float)) and v > 0:
        return datetime.fromtimestamp(v, tz=timezone.utc).isoformat()
    return str(v) if v else None


def fetch(max_total: int) -> list[Listing]:
    out, offset = [], 0
    while True:
        data = _gql({"o": offset, "p": max_total})
        items = data.get("list") or []
        out += [normalize(a) for a in items if not a.get("reserved")]
        offset += 100
        if not items or offset >= (data.get("totalCount") or 0) or offset >= 2000:
            break
        http.polite_pause()
    return out


def detail(l: Listing) -> Listing:
    return l  # список уже містить усе потрібне

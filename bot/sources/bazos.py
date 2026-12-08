"""reality.bazos.cz — оренда квартир у Празі (HTML). Багато шахраїв — тому позначка в сповіщенні."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .. import http, textparse as tp
from ..models import Listing

BASE = "https://reality.bazos.cz"
# PSČ 11000 = центр Праги, радіус 15 км
_DATE = re.compile(r"\[\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})\s*\]")
SEARCH = BASE +"/pronajmu/byt/{offset}?hledat=&hlokalita=11000&humkreis=15&cenaod=&cenado={max_rent}&order="


def parse_list(html: str) -> list[Listing]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for card in soup.select("div.inzeraty"):
        a = card.select_one("h2.nadpis a") or card.select_one("h2 a")
        if not a or not a.get("href"):
            continue
        href = a["href"]
        url = href if href.startswith("http") else BASE + href
        m = re.search(r"/inzerat/(\d+)/", url)
        if not m:
            continue
        price_txt = (card.select_one(".inzeratycena") or {}).get_text(" ", strip=True) if card.select_one(".inzeratycena") else ""
        loc = card.select_one(".inzeratylok")
        popis = card.select_one(".popis")
        price = tp.parse_prices("cena " + price_txt)["rent"] if price_txt else None
        title = a.get_text(" ", strip=True)
        desc = popis.get_text(" ", strip=True) if popis else ""
        img = card.select_one("img")
        image = img.get("src") if img else None
        posted = None
        when = _DATE.search(card.get_text(" ", strip=True))  # «- [5.12. 2026]» поруч із заголовком
        if when:
            day, month, year = (int(x) for x in when.groups())
            posted = f"{year:04d}-{month:02d}-{day:02d}"
        out.append(Listing(
            id=f"bazos:{m.group(1)}", source="bazos", url=url, title=title, image=image, published=posted,
            disposition=tp.disposition_from_text(title + " " + desc), rent=price,
            quarter=loc.get_text(" ", strip=True) if loc else "", description=desc,
        ))
    return out


def fetch(max_rent: int) -> list[Listing]:
    out = []
    for offset in ("", "20/", "40/"):
        html = http.get_text(SEARCH.format(offset=offset, max_rent=max_rent))
        page = parse_list(html)
        out += page
        if len(page) < 20:
            break
        http.polite_pause()
    return out


def detail(l: Listing) -> Listing | None:
    r = http.request("GET", l.url)
    if r.status_code in (404, 410):
        return None
    ad = l.id.split(":", 1)[1]
    if f"/inzerat/{ad}" not in (r.url or l.url):  # зняте оголошення Bazoš перекидає на список
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    d = soup.select_one(".popisdetail")
    if d:
        l.description = d.get_text("\n", strip=True)
    if l.rent is None:
        l.rent = tp.parse_prices(l.description)["rent"]
    return l

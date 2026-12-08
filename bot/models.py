from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Listing:
    """Оголошення в єдиному форматі для всіх джерел."""

    id: str                      # "<source>:<id>", унікальний
    source: str                  # sreality / bezrealitky / ulovdomov / bazos / tg:<channel>
    url: str
    title: str = ""
    disposition: str = ""        # 1+kk, 1+1, 2+kk, pokoj, garsoniéra, ...
    area: float | None = None
    rent: int | None = None      # оренда, Kč/міс (за весь об'єкт / кімнату для двох)
    fees: int | None = None      # poplatky / zálohy, якщо відомі
    energy_included: bool | None = None  # чи вже включені електрика/газ
    all_inclusive: bool = False  # «vše v ceně» — rent уже містить усе
    deposit: int | None = None
    commission: int | None = None
    agency: bool | None = None   # True = агентство/маклер, False = власник, None = невідомо
    furnished: str | None = None  # "yes" / "partial" / "no" / None
    available_from: str | None = None  # YYYY-MM-DD
    quarter: str = ""            # Žižkov, Vršovice, ...
    district: str = ""           # "Praha 3"
    description: str = ""
    is_room: bool = False
    phone: str | None = None     # телефон, якщо вдалося знайти
    contact: str | None = None   # інший контакт (@username у Telegram, e-mail)
    image: str | None = None     # URL першого фото
    published: str | None = None  # коли опубліковано (ISO дата / дата й час), якщо джерело дає
    more_url: str | None = None   # повний текст оголошення деінде (TG-анонс → inzerko.cz)
    # --- заповнює analyze ---
    total: int | None = None
    total_note: str = ""
    score: int = 0
    signals: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    reject: str | None = None    # причина відсіву

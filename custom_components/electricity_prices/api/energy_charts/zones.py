"""
The bidding zones whose prices may be used and passed on.

Energy-Charts knows more zones, but only these come from SMARD under CC BY 4.0; it allows the others for private and
internal use only.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ElectricityPricesZone:
    """
    One bidding zone.

    Attributes:
        code: Its code at Energy-Charts, used as the ID of the home.
        name: What the setup and the device call it.
        country: ISO 3166-1 alpha-2 code of the country it is offered for.
        timezone: IANA name of the time zone its days run in.
        currency: ISO 4217 code of what households there pay in. The exchange itself quotes every zone in euro.
        smard_id: The number of its price series at SMARD.

    """

    code: str
    name: str
    country: str
    timezone: str
    currency: str
    smard_id: int


ZONES: dict[str, ElectricityPricesZone] = {
    zone.code: zone
    for zone in (
        ElectricityPricesZone("DE-LU", "Germany and Luxembourg", "DE", "Europe/Berlin", "EUR", 4169),
        ElectricityPricesZone("AT", "Austria", "AT", "Europe/Vienna", "EUR", 4170),
        ElectricityPricesZone("BE", "Belgium", "BE", "Europe/Brussels", "EUR", 4996),
        ElectricityPricesZone("CH", "Switzerland", "CH", "Europe/Zurich", "CHF", 259),
        ElectricityPricesZone("CZ", "Czechia", "CZ", "Europe/Prague", "CZK", 261),
        ElectricityPricesZone("DK1", "Denmark West", "DK", "Europe/Copenhagen", "DKK", 252),
        ElectricityPricesZone("DK2", "Denmark East", "DK", "Europe/Copenhagen", "DKK", 253),
        ElectricityPricesZone("FR", "France", "FR", "Europe/Paris", "EUR", 254),
        ElectricityPricesZone("HU", "Hungary", "HU", "Europe/Budapest", "HUF", 262),
        ElectricityPricesZone("IT-North", "Italy North", "IT", "Europe/Rome", "EUR", 255),
        ElectricityPricesZone("NL", "Netherlands", "NL", "Europe/Amsterdam", "EUR", 256),
        ElectricityPricesZone("NO2", "Norway South", "NO", "Europe/Oslo", "NOK", 4997),
        ElectricityPricesZone("PL", "Poland", "PL", "Europe/Warsaw", "PLN", 257),
        ElectricityPricesZone("SE4", "Sweden South", "SE", "Europe/Stockholm", "SEK", 258),
        ElectricityPricesZone("SI", "Slovenia", "SI", "Europe/Ljubljana", "EUR", 260),
    )
}

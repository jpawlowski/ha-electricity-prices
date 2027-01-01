"""The bidding zones of Europe, with the codes that every source of exchange prices uses here."""

from .exchange_price import ElectricityPricesZone

ZONES = {
    zone.code: zone
    for zone in (
        ElectricityPricesZone("DE-LU", "Germany and Luxembourg", "DE", "Europe/Berlin", further_countries=("LU",)),
        ElectricityPricesZone("AT", "Austria", "AT", "Europe/Vienna"),
        ElectricityPricesZone("BE", "Belgium", "BE", "Europe/Brussels"),
        ElectricityPricesZone("BG", "Bulgaria", "BG", "Europe/Sofia"),
        ElectricityPricesZone("CH", "Switzerland", "CH", "Europe/Zurich", "CHF"),
        ElectricityPricesZone("CZ", "Czechia", "CZ", "Europe/Prague", "CZK"),
        ElectricityPricesZone("DK1", "Denmark West", "DK", "Europe/Copenhagen", "DKK"),
        ElectricityPricesZone("DK2", "Denmark East", "DK", "Europe/Copenhagen", "DKK"),
        ElectricityPricesZone("EE", "Estonia", "EE", "Europe/Tallinn"),
        ElectricityPricesZone("ES", "Spain", "ES", "Europe/Madrid"),
        ElectricityPricesZone("FI", "Finland", "FI", "Europe/Helsinki"),
        ElectricityPricesZone("FR", "France", "FR", "Europe/Paris"),
        ElectricityPricesZone("GR", "Greece", "GR", "Europe/Athens"),
        ElectricityPricesZone("HR", "Croatia", "HR", "Europe/Zagreb"),
        ElectricityPricesZone("HU", "Hungary", "HU", "Europe/Budapest", "HUF"),
        ElectricityPricesZone("IE-SEM", "Ireland", "IE", "Europe/Dublin"),
        ElectricityPricesZone("IT-North", "Italy North", "IT", "Europe/Rome"),
        ElectricityPricesZone("IT-Centre-North", "Italy Centre-North", "IT", "Europe/Rome"),
        ElectricityPricesZone("IT-Centre-South", "Italy Centre-South", "IT", "Europe/Rome"),
        ElectricityPricesZone("IT-South", "Italy South", "IT", "Europe/Rome"),
        ElectricityPricesZone("IT-Calabria", "Italy Calabria", "IT", "Europe/Rome"),
        ElectricityPricesZone("IT-Sicily", "Italy Sicily", "IT", "Europe/Rome"),
        ElectricityPricesZone("IT-Sardinia", "Italy Sardinia", "IT", "Europe/Rome"),
        ElectricityPricesZone("LT", "Lithuania", "LT", "Europe/Vilnius"),
        ElectricityPricesZone("LV", "Latvia", "LV", "Europe/Riga"),
        ElectricityPricesZone("NL", "Netherlands", "NL", "Europe/Amsterdam"),
        ElectricityPricesZone("NO1", "Norway East (Oslo)", "NO", "Europe/Oslo", "NOK"),
        ElectricityPricesZone("NO2", "Norway South (Kristiansand)", "NO", "Europe/Oslo", "NOK"),
        ElectricityPricesZone("NO3", "Norway Central (Trondheim)", "NO", "Europe/Oslo", "NOK"),
        ElectricityPricesZone("NO4", "Norway North (Tromsø)", "NO", "Europe/Oslo", "NOK"),
        ElectricityPricesZone("NO5", "Norway West (Bergen)", "NO", "Europe/Oslo", "NOK"),
        ElectricityPricesZone("PL", "Poland", "PL", "Europe/Warsaw", "PLN"),
        ElectricityPricesZone("PT", "Portugal", "PT", "Europe/Lisbon"),
        ElectricityPricesZone("RO", "Romania", "RO", "Europe/Bucharest", "RON"),
        ElectricityPricesZone("SE1", "Sweden North (Luleå)", "SE", "Europe/Stockholm", "SEK"),
        ElectricityPricesZone("SE2", "Sweden North-Central (Sundsvall)", "SE", "Europe/Stockholm", "SEK"),
        ElectricityPricesZone("SE3", "Sweden South-Central (Stockholm)", "SE", "Europe/Stockholm", "SEK"),
        ElectricityPricesZone("SE4", "Sweden South (Malmö)", "SE", "Europe/Stockholm", "SEK"),
        ElectricityPricesZone("SI", "Slovenia", "SI", "Europe/Ljubljana"),
        ElectricityPricesZone("SK", "Slovakia", "SK", "Europe/Bratislava"),
    )
}


def zones_in(country: str, zones: frozenset[str]) -> tuple[str, ...]:
    """Return those of the zones that are in a country, in the order of the zones."""
    return tuple(code for code, zone in ZONES.items() if code in zones and country in zone.all_countries)

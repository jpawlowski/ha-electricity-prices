#!/usr/bin/env python3
"""
Generate the page that lists the amounts filled in for each country, with their sources.

Reads logic/price/official_fees.py and writes docs/user/docs/official-amounts.md.

Usage:
    script/docs/generate-official-amounts.py           # Generate/update the file
    script/docs/generate-official-amounts.py --check    # Verify file is up-to-date (CI)
"""

from datetime import timedelta
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUTPUT_FILE = REPO_ROOT / "docs" / "user" / "docs" / "official-amounts.md"

# As the top package, so that the one of the integration does not load Home Assistant
sys.path.insert(0, str(REPO_ROOT / "custom_components" / "electricity_prices" / "logic"))

from price.official_fees import MARKETS, ElectricityPricesMarket, ElectricityPricesOfficialFee  # noqa: E402

KINDS = {
    "margin": "Supplier margin",
    "grid_fee": "Grid fee",
    "energy_tax": "Electricity tax",
    "levy": "Levies",
    "percentage": "Percentage on other components",
    "vat": "VAT",
}

UNITS = {
    "EUR": "€",
    "CHF": "CHF",
    "DKK": "kr",
    "NOK": "kr",
    "SEK": "kr",
    "PLN": "zł",
    "CZK": "Kč",
    "HUF": "Ft",
    "RON": "lei",
}

COUNTRIES = {
    "AT": ("Austria", "VAT is 19 % in Jungholz and Mittelberg. A separate meter for interruptible devices pays less of the Erneuerbaren-Förderbeitrag. Some towns add a Gebrauchsabgabe in percent of the grid fee."),
    "BE": ("Belgium", "With the social tariff you pay a lower tax. The levies are for green and combined heat and power certificates, which depend on your region and supplier."),
    "BG": ("Bulgaria", "Nearly all households have a regulated price that does not follow the exchange. We could not read the VAT in an official source."),
    "CH": ("Switzerland", "Households buy from their local grid company, whose tariffs are set in advance. The exchange price plus fees is not what you pay, even where the company offers a dynamic tariff. What Swissgrid charges for system services (2027: 0.0019 CHF) is often part of the grid fee, so it is not filled in."),
    "CZ": ("Czechia", "We could not read the electricity tax in an official source."),
    "DE": ("Germany", "The electricity tax is cut for 2027 only. The Konzessionsabgabe depends on the size of your town."),
    "DK": ("Denmark", "The cut of the electricity tax ends on 2027-12-31. From 2028 on, the law sets 0.609 kr at the price level of 2015, which is adjusted every year. The amount for 2028 is not published yet, but will be far higher than 0.008 kr. The two Energinet tariffs can be part of what your bill calls transport. If you enter that as your grid fee, delete the two."),
    "EE": ("Estonia", "The tax more than doubles on 2027-05-01. Elering can change the Varustuskindluse tasu during the year. What Elering charges for balancing is part of the supplier margin."),
    "ES": ("Spain", "For the tariff 2.0TD, up to 15 kW, on the mainland and the Balearic Islands. National holidays have the cheapest period all day, which the integration does not know. VAT and the electricity tax were lower from 2026-03-22 to 2026-05-31. The tax is at least 0.001 € per kWh."),
    "FI": ("Finland", "No change for 2027 was published when we checked."),
    "FR": ("France", "For the mainland; Corsica has another VAT. The tax of 0.03062 € ends on 2027-01-31, and the amount from 2027-02-01 on was not published when we checked. The grid fee (TURPE) is the same nationwide, but depends on the option of your contract and on local off-peak hours."),
    "GR": ("Greece", "The ΥΚΩ rises in steps with what you use, and the ΕΤΜΕΑΡ for 2027 was not published when we checked."),
    "HR": ("Croatia", "Households pay no electricity tax ([Zakon o trošarinama, article 105](https://narodne-novine.nn.hr/clanci/sluzbeni/2018_11_106_2058.html)). The grid fee is the same nationwide, but depends on your tariff model (white, blue, red, black)."),
    "HU": ("Hungary", "Nearly all households have a regulated price that does not follow the exchange. The grid fee is the same nationwide; we could only read it at a grid operator, not at the regulator, so it is for you to enter."),
    "IE": ("Ireland", "Households pay no electricity tax, and the PSO levy is per month. In Northern Ireland, which is in the same price zone, VAT is 5 %. The 9 % end on 2030-12-31."),
    "IT": ("Italy", "The grid fee has only these parts per kWh. The accisa is 0.0227 €, but main residences up to 3 kW pay none for the first 150 kWh of a month. ARERA can change ASOS and ARIM every quarter. Network losses and dispatching depend on your contract."),
    "LT": ("Lithuania", "We could not read the VIAP at the regulator. The grid fee depends on your plan."),
    "LU": ("Luxembourg", "Up to 25,000 kWh a year. The amount of the Mécanisme de compensation is negative, because the state pays a part of the price through it. If Home Assistant is set to Luxembourg, a home in the zone Germany and Luxembourg gets these amounts. A [second regulation](https://data.legilux.public.lu/eli/etat/leg/rilr/2026/12/22/a699/jo) sets the same amount for 2027."),
    "LV": ("Latvia", "Households pay no electricity tax. The grid fee depends on your plan."),
    "NL": ("Netherlands", "For the first 10,000 kWh a year. The grid is paid by connection, and the tax credit is an amount per year."),
    "NO": ("Norway", "In NO4, VAT counts with 0 %, and the Elavgift is for you to enter: households in Finnmark and seven municipalities in the north of Troms pay none, all others 0.0732 kr in 2027. NO4 also reaches into the northeast of Trøndelag, according to the encyclopedia Store norske leksikon. VAT is due there, so turn automatic updates off and enter 25 % if you live there. The grid companies often state their prices with all of these fees included; then enter the grid fee without them."),
    "PL": ("Poland", "Your contract may state the Akcyza as a part of the energy price; then delete it."),
    "PT": ("Portugal", "For the mainland. VAT is 6 % on the first 200 kWh of a month up to 6.9 kVA, otherwise 23 %, so it is for you to enter. The grid fee is the same nationwide, but depends on your tariff option."),
    "RO": ("Romania", "The cogeneration levy changed twice during 2026. We could not read the excise for 2027 in an official source, and the cost of the green certificates differs a little by supplier. The transport tariff of 2026 is missing, so prices before 2027 are too low."),
    "SE": ("Sweden", "In SE1 with the reduction for the north (0.096 kr). In SE2 it depends on the municipality, so the tax is for you to enter. In SE3, Torsby, Malung-Sälen, Mora, Orsa and Älvdalen have the reduction as well, so turn automatic updates off and enter 0.266 kr for 2027 there. A bill (Prop. 2026/27:34) would lower the full tax to 0.36 kr from 2027-02-01 on, but was not adopted when we checked."),
    "SI": ("Slovenia", "The grid fee is the same nationwide, but has five blocks of hours that differ by season and year. A rise of the Prispevek za energetsko učinkovitost to 0.0012 € was announced for December 2026, but no adopted text was found when we checked."),
    "SK": ("Slovakia", "The TPS for 2027 was not to be found in an official source."),
}  # fmt: skip

HEADER = """---
comments: false
---

# Official amounts per country

These are the taxes, levies and nationwide grid charges that the integration counts [automatically](price-components.md#taxes-and-levies), or fills your own list with. All are **without VAT** and per kWh, in the main unit of the currency, the way you enter them. Each was read at the office, regulator, transmission system operator or in the law that the last column links.

**Compare them with your bill.** They are no promise: laws change during the year, and some households pay other amounts. What is for you to enter depends on your supplier, your grid operator, your town or your contract, or had no official source we could read. You enter it under **Electricity Supplier** and **Grid and Location**.

An amount without a last day applies until further notice. Where the last row of a fee has one, the amount was set for a limited time and the next one was not known when we checked. It goes on counting after that day, and the integration tells you, see [When an official amount has ended](price-components.md#when-an-official-amount-has-ended).

{/* Generated by script/docs/generate-official-amounts.py from logic/price/official_fees.py. Do not edit. */}
"""


def _name(fee: ElectricityPricesOfficialFee) -> str:
    """Return what the tables call a fee."""
    return fee.name or KINDS[fee.kind]


def _decimal(amount: float) -> str:
    """Return an amount without an exponent and without zeros at the end."""
    return f"{amount:.6f}".rstrip("0").rstrip(".")


def _unique(names: list[str]) -> str:
    """Return names as one cell, each of them once."""
    return ", ".join(dict.fromkeys(names)) or "–"


def _rows(fee: ElectricityPricesOfficialFee, market: ElectricityPricesMarket) -> list[str]:
    """Return the amounts of a fee as rows of a table."""
    zones = f" ({', '.join(sorted(fee.zones))})" if fee.zones else ""
    rows = []
    for index, amount in enumerate(fee.amounts):
        following = fee.amounts[index + 1].start if index + 1 < len(fee.amounts) else None
        value = f"{amount.value:g} %" if fee.in_percent else f"{_decimal(amount.value)} {UNITS[market.currency]}"
        end = following - timedelta(days=1) if following else amount.end
        name = f"{fee.name}{zones}"
        source = amount.source.replace("(", "%28").replace(")", "%29")
        rows.append(
            f"| {KINDS[fee.kind]} | {name.strip()} | {value} | {amount.start or 'before 2026'} | {end or ''} |"
            f" [Source]({source}) |"
        )
    return rows


def generate() -> str:
    """Return the page."""
    countries = sorted(MARKETS, key=lambda code: COUNTRIES[code][0])
    lines = [HEADER, "## Overview", "", "| Country | Automatic | For you to enter | Checked on |", "|---|---|---|---|"]
    for code in countries:
        market = MARKETS[code]
        filled = _unique([_name(fee) for fee in market.fees if fee.amounts])
        missing = _unique(
            [
                _name(fee) + (f" ({', '.join(sorted(fee.zones))})" if fee.zones else "")
                for fee in market.fees
                if not fee.amounts
            ]
        )
        name = COUNTRIES[code][0]
        lines.append(f"| [{name}](#{name.lower()}) | {filled} | {missing} | {market.checked.isoformat()} |")
    for code in countries:
        name, note = COUNTRIES[code]
        market = MARKETS[code]
        lines += ["", f"## {name}", "", note]
        rows = [row for fee in market.fees for row in _rows(fee, market)]
        if rows:
            lines += ["", "| Type | Name | Amount | First day | Last day | |", "|---|---|---|---|---|---|", *rows]
    return "\n".join(lines) + "\n"


def main() -> int:
    """Write the page, or check it."""
    page = generate()
    if "--check" in sys.argv[1:]:
        if OUTPUT_FILE.exists() and OUTPUT_FILE.read_text(encoding="utf-8") == page:
            return 0
        print(f"{OUTPUT_FILE.relative_to(REPO_ROOT)} is out of date.")
        print("  Run: script/docs/generate-official-amounts.py")
        return 1
    OUTPUT_FILE.write_text(page, encoding="utf-8")
    print(f"Wrote {OUTPUT_FILE.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

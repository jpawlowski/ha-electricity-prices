"""
What a household pays per kWh on top of the exchange price, by country, with the official amounts where all pay the same.

Only amounts read in a law or at a tax office, regulator or transmission system operator belong here, each with that
source. What depends on the supplier, the grid operator, the town or the consumption has no amount.

Before adding a tax, look for an exemption of households: the general rate for "non-business use" may not be theirs.

To add a year, append an amount with its first day and set `checked`. Never change or remove the amount before it: it
prices the past, and it is how `find_new_amounts()` recognizes an entry that is out of date. A fee that ends gets a 0.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .components import PERCENT_KINDS, ElectricityPricesComponentKind as Kind


@dataclass(frozen=True, slots=True)
class ElectricityPricesOfficialAmount:
    """
    An amount of a fee, which holds until the next one starts.

    Attributes:
        value: Per kWh in the base unit of the currency, without VAT, or in percent.
        source: Where it was read.
        start: The first day, or None for one that is older than this table.
        end: The last day, where it was set for a limited time and what follows is not known. Only the last amount of a
            fee has one. It still counts after that day, but `find_ended_amounts()` reports it.

    """

    value: float
    source: str
    start: date | None = None
    end: date | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesOfficialFee:
    """
    A fee a household pays per kWh.

    Attributes:
        kind: The kind of component it is entered as.
        name: What the bill calls it. Without one, the entry is named after its kind.
        amounts: The amounts, oldest first, or none where it is for the user to enter.
        limits: The times it applies to, as a component has them.
        zones: The price zones it applies in, or None for the whole country.
        replaces: The kind a source would include it as, where that is another one than `kind`.

    """

    kind: Kind
    name: str = ""
    amounts: tuple[ElectricityPricesOfficialAmount, ...] = ()
    limits: dict[str, Any] = field(default_factory=dict)
    zones: frozenset[str] | None = None
    replaces: Kind | None = None

    @property
    def part(self) -> Kind:
        """Return which part of a price it is."""
        return self.replaces or self.kind

    @property
    def in_percent(self) -> bool:
        """Return whether its amounts are percentages."""
        return self.kind in PERCENT_KINDS


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesMarket:
    """
    What households in a country pay per kWh, in the order of the list.

    Attributes:
        fees: The fees. VAT is the last one.
        currency: ISO 4217 code of the amounts.
        checked: The day the amounts were last compared with their sources.

    """

    fees: tuple[ElectricityPricesOfficialFee, ...]
    currency: str = "EUR"
    checked: date = date(2027, 1, 1)


_Amount = ElectricityPricesOfficialAmount
_Fee = ElectricityPricesOfficialFee
_Market = ElectricityPricesMarket

_2026 = date(2026, 1, 1)
_2027 = date(2027, 1, 1)
_2028 = date(2028, 1, 1)
_2029 = date(2029, 1, 1)
_END_2027 = date(2027, 12, 31)

_SUMMER = [str(month) for month in range(4, 10)]
_WINTER = [str(month) for month in (1, 2, 3, 10, 11, 12)]
_WORKDAYS = [str(day) for day in range(5)]

_MARGIN = _Fee(kind=Kind.MARGIN)
_GRID_FEE = _Fee(kind=Kind.GRID_FEE)
_ENERGY_TAX = _Fee(kind=Kind.ENERGY_TAX)
_LEVY = _Fee(kind=Kind.LEVY)


def _vat(percent: float, source: str, *zones: str) -> ElectricityPricesOfficialFee:
    """Return a VAT that is older than this table."""
    return _Fee(kind=Kind.VAT, amounts=(_Amount(percent, source),), zones=frozenset(zones) or None)


_NETZTRANSPARENZ = "https://www.netztransparenz.de/de-de/Erneuerbare-Energien-und-Umlagen"
_KWKG = f"{_NETZTRANSPARENZ}/KWKG/KWKG-Umlage/KWKG-Umlagen-%C3%9Cbersicht/KWKG-Umlage"
_OFFSHORE = (
    f"{_NETZTRANSPARENZ}/Sonstige-Umlagen/Offshore-Netzumlage/Offshore-Netzumlagen-%C3%9Cbersicht/Offshore-Netzumlage"
)
_NETZNUTZUNG = (
    f"{_NETZTRANSPARENZ}/Sonstige-Umlagen/Aufschlag-f%C3%BCr-besondere-Netznutzung-19-StromNEV-Umlage/"
    "%C3%9Cbersicht-Aufschlag-f%C3%BCr-besondere-Netznutzung/Aufschlag-f%C3%BCr-besondere-Netznutzung"
)
_STROMSTG = "https://www.gesetze-im-internet.de/stromstg/BJNR037810999.html"

_GERMANY = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Stromsteuer",
            amounts=(
                _Amount(0.0205, _STROMSTG),
                # § 16 (2) cuts it for a year
                _Amount(0.001, _STROMSTG, _2027),
                _Amount(0.0205, _STROMSTG, _2028),
            ),
        ),
        _Fee(kind=Kind.LEVY, name="Konzessionsabgabe"),
        _Fee(
            kind=Kind.LEVY,
            name="KWKG-Umlage",
            amounts=(_Amount(0.00446, f"{_KWKG}-2026", _2026), _Amount(0.00451, f"{_KWKG}-2027", _2027, _END_2027)),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Offshore-Netzumlage",
            amounts=(
                _Amount(0.00941, f"{_OFFSHORE}-2026", _2026),
                _Amount(0.01143, f"{_OFFSHORE}-2027", _2027, _END_2027),
            ),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Aufschlag für besondere Netznutzung",
            amounts=(
                _Amount(0.01559, f"{_NETZNUTZUNG}-2026", _2026),
                _Amount(0.02027, f"{_NETZNUTZUNG}-2027", _2027, _END_2027),
            ),
        ),
        _vat(19, "https://www.gesetze-im-internet.de/ustg_1980/__12.html"),
    )
)

_LEGILUX = "https://data.legilux.public.lu/filestore/eli/etat/leg/rilr"
_LU_RATES = "https://douanes.public.lu/content/dam/douanes/fr/accises/taux-accises-lu-01072026.pdf"

_LUXEMBOURG = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(kind=Kind.ENERGY_TAX, name="Taxe électricité", amounts=(_Amount(0.001, _LU_RATES),)),
        # Negative: the state pays a part of the price through it
        _Fee(
            kind=Kind.LEVY,
            name="Mécanisme de compensation",
            amounts=(
                _Amount(
                    -0.001,
                    f"{_LEGILUX}/2025/12/19/a624/jo/fr/html/eli-etat-leg-rilr-2025-12-19-a624-jo-fr-html.html",
                    _2026,
                ),
                _Amount(
                    -0.0371,
                    # A699 of 2026-12-22 sets the same for 2027
                    "https://data.legilux.public.lu/eli/etat/leg/rilr/2026/07/16/a353/jo",
                    date(2026, 8, 1),
                    _END_2027,
                ),
            ),
        ),
        _vat(8, _LU_RATES),
    )
)

_AT_TAX = "https://www.ris.bka.gv.at/GeltendeFassung.wxe?Abfrage=Bundesnormen&Gesetzesnummer=10005027"
_AT_LEVY_2026 = "https://www.ris.bka.gv.at/Dokumente/BgblAuth/BGBLA_2025_II_301/BGBLA_2025_II_301.html"
_AT_LEVY_2027 = "https://www.bmf.gv.at/presse/pressemeldungen/2026/november-2026/oekostrompauschale.html"

_AUSTRIA = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        # Sommer-Nieder-Arbeitspreis
        _Fee(kind=Kind.GRID_FEE, limits={"windows": ["10:00-16:00"], "months": _SUMMER}),
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Elektrizitätsabgabe",
            amounts=(_Amount(0.001, _AT_TAX, _2026), _Amount(0.015, _AT_TAX, _2027)),
        ),
        # 0.583 ct for the use of the grid and 0.037 ct for its losses
        _Fee(
            kind=Kind.LEVY,
            name="Erneuerbaren-Förderbeitrag",
            amounts=(_Amount(0.0062, _AT_LEVY_2026, _2026), _Amount(0, _AT_LEVY_2027, _2027, _END_2027)),
        ),
        _vat(
            20,
            "https://www.ris.bka.gv.at/NormDokument.wxe?Abfrage=Bundesnormen&Gesetzesnummer=10004873&Artikel=&Paragraf=10",
        ),
    )
)

_SWISSGRID = "https://www.swissgrid.ch/dam/swissgrid/customers/topics/tariffs/Tabelle-Tarife-de.pdf"

_SWITZERLAND = _Market(
    currency="CHF",
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.LEVY,
            name="Netzzuschlag",
            amounts=(_Amount(0.023, "https://www.fedlex.admin.ch/eli/cc/2017/763/de"),),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Stromreserve",
            amounts=(_Amount(0.0041, _SWISSGRID, _2026), _Amount(0.0017, _SWISSGRID, _2027, _END_2027)),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Solidarisierte Kosten",
            amounts=(_Amount(0.0005, _SWISSGRID, _2026), _Amount(0.0019, _SWISSGRID, _2027, _END_2027)),
        ),
        _vat(8.1, "https://www.fedlex.admin.ch/eli/cc/2009/615/de"),
    ),
)

_BELASTINGDIENST = (
    "https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/overige_belastingen/"
    "belastingen_op_milieugrondslag/energiebelasting/energiebelasting"
)

_NETHERLANDS = _Market(
    fees=(
        # The grid is paid by connection
        _MARGIN,
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Energiebelasting",
            amounts=(_Amount(0.09161, _BELASTINGDIENST, _2026), _Amount(0.08802, _BELASTINGDIENST, _2027, _END_2027)),
        ),
        _vat(
            21,
            "https://www.rijksoverheid.nl/documenten/vraag-en-antwoord/belasting-betalen/betaal-ik-btw-over-mijn-energiebelasting",
        ),
    )
)

_BE_EXCISE = "https://www.ejustice.just.fgov.be/eli/wet/2004/12/27/2004021170/justel"
# The version in force until 2026-10-31, article 419, i), 2), b)
_BE_EXCISE_2026 = (
    "https://www.ejustice.just.fgov.be/cgi_loi/article.pl?language=nl&arch=071&lg_txt=nl&type=&sort="
    "&numac_search=2004021170&cn_search=2004122730&caller=eli&&view_numac=2004122730nl"
)

_BELGIUM = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        # Green and CHP certificates, by region and supplier
        _LEVY,
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Bijzondere accijns / accise spécial",
            amounts=(
                _Amount(0.046, _BE_EXCISE_2026, date(2026, 8, 1)),
                _Amount(0.0422, _BE_EXCISE, date(2026, 11, 1)),
                _Amount(0.0392, _BE_EXCISE, _2027),
                _Amount(0.0362, _BE_EXCISE, _2028),
                _Amount(0.0342, _BE_EXCISE, _2029),
            ),
        ),
        _vat(
            6,
            "https://www.cwape.be/sites/default/files/cwape-documents/"
            "SYNTHESE%20DES%20TARIFS%20DE%20DISTRIBUTION%20ELEC%202026%20(FR)-m%C3%A0j%203.02.2026.pdf",
        ),
    )
)

_FR_EXCISE = (
    "https://www.ecologie.gouv.fr/sites/default/files/documents/"
    "Guide%202026%20sur%20fiscalit%C3%A9%20des%20%C3%A9nergies.pdf"
)

_FRANCE = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Accise sur l’électricité",
            amounts=(
                _Amount(0.02998, _FR_EXCISE, date(2025, 8, 1)),
                _Amount(0.03085, _FR_EXCISE, date(2026, 2, 1)),
                _Amount(0.03062, _FR_EXCISE, date(2026, 8, 1), date(2027, 1, 31)),
            ),
        ),
        _vat(
            20,
            "https://www.energie-info.fr/fiche_pratique/cspe-ticgn-cta-tva-toutes-les-taxes-sur-ma-facture/",
        ),
    )
)

_SKATTEVERKET = "https://www.skatteverket.se/foretag/skatterochavdrag/punktskatter/energiskatter/skattpael"

_SWEDEN = _Market(
    currency="SEK",
    fees=(
        _MARGIN,
        _GRID_FEE,
        # The reduced tax of the north goes by municipality: all of SE1 and some of SE2 have it
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Energiskatt",
            amounts=(_Amount(0.264, _SKATTEVERKET, _2026), _Amount(0.266, _SKATTEVERKET, _2027, _END_2027)),
            zones=frozenset({"SE1"}),
        ),
        _Fee(kind=Kind.ENERGY_TAX, name="Energiskatt", zones=frozenset({"SE2"})),
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Energiskatt",
            amounts=(_Amount(0.36, _SKATTEVERKET, _2026), _Amount(0.362, _SKATTEVERKET, _2027, _END_2027)),
            zones=frozenset({"SE3", "SE4"}),
        ),
        _vat(25, "https://data.riksdagen.se/dokument/sfs-2023-200.text"),
    ),
)

_NO_TAX_2026 = "https://lovdata.no/dokument/STV/forskrift/2025-12-18-2760"
_NO_TAX_2027 = "https://lovdata.no/dokument/STV/forskrift/2026-12-14-2941"
_NO_SOUTH = ("NO1", "NO2", "NO3", "NO5")

_NORWAY = _Market(
    currency="NOK",
    fees=(
        _MARGIN,
        _GRID_FEE,
        # Day on workdays, the rest is night and weekend; the usual split, though every grid company sets its own
        _Fee(kind=Kind.GRID_FEE, limits={"windows": ["06:00-22:00"], "weekdays": _WORKDAYS}),
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Elavgift",
            amounts=(_Amount(0.0713, _NO_TAX_2026, _2026), _Amount(0.0732, _NO_TAX_2027, _2027, _END_2027)),
            zones=frozenset(_NO_SOUTH),
        ),
        # Households in Finnmark and the north of Troms pay none
        _Fee(kind=Kind.ENERGY_TAX, name="Elavgift", zones=frozenset({"NO4"})),
        _Fee(
            kind=Kind.LEVY,
            name="Enova-avgift",
            amounts=(_Amount(0.01, "https://lovdata.no/dokument/SF/forskrift/2001-12-10-1377"),),
        ),
        _vat(25, "https://lovdata.no/dokument/STV/forskrift/2026-12-14-2926", *_NO_SOUTH),
        # Households in Nordland, Troms and Finnmark pay none
        _vat(0, "https://lovdata.no/dokument/NL/lov/2009-06-19-58/KAPITTEL_6", "NO4"),
    ),
)

_DK_TARIFFS_2026 = "https://www.energinet.dk/media/ikylsqle/energinets-tarifkatalog-2026.pdf"
_DK_TARIFFS_2027 = "https://www.energinet.dk/media/y4sp1f0e/energinets-tarifkatalog-2027.pdf"

_DENMARK = _Market(
    currency="DKK",
    fees=(
        _MARGIN,
        # Tarifmodel 3.0: lavlast, højlast and spidslast; the last two differ by season
        _Fee(kind=Kind.GRID_FEE, limits={"windows": ["00:00-06:00"]}),
        *(
            _Fee(kind=Kind.GRID_FEE, limits={"windows": windows, "months": months})
            for months in (_WINTER, _SUMMER)
            for windows in (["06:00-17:00", "21:00-24:00"], ["17:00-21:00"])
        ),
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Elafgift",
            amounts=(_Amount(0.008, "https://www.retsinformation.dk/api/pdf/254537", _2026, _END_2027),),
        ),
        # Levies, because the limited grid fees would replace an unlimited one
        _Fee(
            kind=Kind.LEVY,
            name="Energinet systemtarif",
            amounts=(_Amount(0.072, _DK_TARIFFS_2026, _2026), _Amount(0.049, _DK_TARIFFS_2027, _2027, _END_2027)),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Energinet nettarif",
            amounts=(_Amount(0.043, _DK_TARIFFS_2026, _2026), _Amount(0.056, _DK_TARIFFS_2027, _2027, _END_2027)),
        ),
        _vat(25, "https://info.skat.dk/data.aspx?oid=1921136"),
    ),
)

_VERO = "https://vero.fi/yritykset-ja-yhteisot/verot-ja-maksut/valmisteverotus/sahkovero/verotaulukot/"

_FINLAND = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(kind=Kind.ENERGY_TAX, name="Sähkövero", amounts=(_Amount(0.0224, _VERO),)),
        _Fee(
            kind=Kind.LEVY,
            name="Huoltovarmuusmaksu",
            amounts=(_Amount(0.00013, _VERO), _Amount(0.00085, _VERO, date(2026, 4, 1))),
        ),
        _vat(
            25.5, "https://www.vero.fi/syventavat-vero-ohjeet/ohje-hakusivu/335806/arvonlis%C3%A4verovelvollisen-opas/"
        ),
    )
)

_BOE = "https://www.boe.es/diario_boe/txt.php?id="
_ES_TOLLS = (f"{_BOE}BOE-A-2025-26348", f"{_BOE}BOE-A-2026-27471")
_ES_CHARGES = ("https://www.boe.es/eli/es/o/2025/12/23/ted1524", f"{_BOE}BOE-A-2026-27419")
_ES_TAX = (
    "https://sede.agenciatributaria.gob.es/Sede/impuestos-especiales-medioambientales/impuesto-especial-sobre-electricidad/"
    "medidas-tributarias-combatir-crisis-energetica-electricidad.html"
)
_ES_VAT = (
    "https://sede.agenciatributaria.gob.es/Sede/ayuda/manuales-videos-folletos/manuales-practicos/manual-iva-2026/"
    "capitulo-01-novedades-destacar-2026/tipos-impositivos.html"
)
_ES_PERIODS = (
    ("valle", {}),
    ("llano", {"windows": ["08:00-10:00", "14:00-18:00", "22:00-24:00"], "weekdays": _WORKDAYS}),
    ("punta", {"windows": ["10:00-14:00", "18:00-22:00"], "weekdays": _WORKDAYS}),
)

_SPAIN = _Market(
    fees=(
        _MARGIN,
        # Tariff 2.0TD, up to 15 kW
        *(
            _Fee(
                kind=kind,
                name=f"{name} {period}",
                limits=limits,
                amounts=tuple(
                    _Amount(value, source, start, end)
                    for value, source, start, end in zip(values, sources, (_2026, _2027), (None, last_day), strict=True)
                ),
            )
            for kind, name, sources, last_day, prices in (
                (
                    Kind.GRID_FEE,
                    "Peaje 2.0TD",
                    _ES_TOLLS,
                    None,
                    ((0.000077, 0.000071), (0.016409, 0.015197), (0.033261, 0.030961)),
                ),
                (
                    Kind.LEVY,
                    "Cargos 2.0TD",
                    _ES_CHARGES,
                    _END_2027,
                    ((0.003215, 0.003079), (0.012858, 0.012316), (0.064292, 0.061581)),
                ),
            )
            for (period, limits), values in zip(_ES_PERIODS, prices, strict=True)
        ),
        # On everything above it in the list
        _Fee(
            kind=Kind.PERCENTAGE,
            name="Impuesto sobre la electricidad",
            replaces=Kind.ENERGY_TAX,
            amounts=(_Amount(5.11269632, _ES_TAX, date(2026, 6, 1)),),
        ),
        _Fee(kind=Kind.VAT, amounts=(_Amount(21, _ES_VAT, date(2026, 6, 1)),)),
    )
)

_ARERA = "https://www.arera.it/fileadmin/allegati/docs"
_IT_LEVIES_2026 = f"{_ARERA}/25/588-2025-R-com-TABELLE.xlsx"
_IT_LEVIES_2027 = f"{_ARERA}/26/533-2026-R-com-TABELLE.xlsx"

_ITALY = _Market(
    fees=(
        _MARGIN,
        _Fee(
            kind=Kind.GRID_FEE,
            name="Trasmissione (σ3)",
            amounts=(
                _Amount(0.0119, f"{_ARERA}/25/575-2025-R-eel-TABELLE_TIT.xlsx", _2026),
                _Amount(0.01211, f"{_ARERA}/26/515-2026-R-eel-TABELLE_TIT.xlsx", _2027, _END_2027),
            ),
        ),
        _Fee(kind=Kind.GRID_FEE, name="UC3", amounts=(_Amount(0.00276, _IT_LEVIES_2026, _2026),)),
        _Fee(kind=Kind.GRID_FEE, name="UC6", amounts=(_Amount(0.00007, _IT_LEVIES_2026, _2026),)),
        # Main residences up to 3 kW pay none for the first 150 kWh of a month
        _Fee(kind=Kind.ENERGY_TAX, name="Accisa"),
        _Fee(
            kind=Kind.LEVY,
            name="ASOS",
            amounts=(
                _Amount(0.028657, _IT_LEVIES_2026, _2026),
                _Amount(0.031515, f"{_ARERA}/26/227-2026-R-com-TABELLE.xlsx", date(2026, 7, 1)),
                _Amount(0.031287, _IT_LEVIES_2027, _2027),
            ),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="ARIM",
            amounts=(_Amount(0.001638, _IT_LEVIES_2026, _2026), _Amount(0.00159, _IT_LEVIES_2027, _2027)),
        ),
        _vat(
            10,
            "https://www.agenziaentrate.gov.it/portale/iva-regole-generali-aliquote-esenzioni-pagamento/"
            "norme-generali-e-aliquote",
        ),
    )
)

_SEJM = "https://api.sejm.gov.pl/eli/acts/DU"

_POLAND = _Market(
    currency="PLN",
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Akcyza",
            amounts=(_Amount(0.005, "https://podatki.gov.pl/akcyza/stawki-podatkowe"),),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Opłata OZE",
            amounts=(
                _Amount(
                    0.0073,
                    "https://www.ure.gov.pl/pl/oze/stawki-oplaty-oze/7857,Wysokosci-stawki-oplaty-OZE-na-dany-rok-kalendarzowy.html",
                    _2026,
                ),
                _Amount(0.0064, "https://www.ure.gov.pl/download/9/16560/522026.pdf", _2027, _END_2027),
            ),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Opłata kogeneracyjna",
            amounts=(
                _Amount(0.003, f"{_SEJM}/2025/1664/text.pdf", _2026),
                _Amount(0.00341, f"{_SEJM}/2026/1577/text.pdf", _2027, _END_2027),
            ),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Opłata jakościowa",
            amounts=(
                _Amount(
                    0.0332,
                    "https://api.sejm.gov.pl/sejm/term10/interpellations/attachment/ATTDSGJY4/i14500-o2.pdf",
                    date(2026, 2, 1),
                ),
                _Amount(0.0358, "https://bip.ure.gov.pl/download/3/21395/PSE.pdf", _2027, _END_2027),
            ),
        ),
        _vat(23, f"{_SEJM}/2026/1263/text.pdf"),
    ),
)

_ELERING = "https://www.elering.ee/artikkel/elering-langetab-varustuskindluse-tasu-42-protsent"

_ESTONIA = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Elektriaktsiis",
            amounts=(
                _Amount(0.0021, "https://www.riigiteataja.ee/akt/103072026015?leiaKehtiv"),
                _Amount(0.00447, "https://www.riigiteataja.ee/akt/103072026015", date(2027, 5, 1)),
            ),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Taastuvenergia tasu",
            amounts=(_Amount(0.0084, _ELERING, _2026), _Amount(0.0082, _ELERING, _2027, _END_2027)),
        ),
        # That of 2026 is as Elering rounds it
        _Fee(
            kind=Kind.LEVY,
            name="Varustuskindluse tasu",
            amounts=(
                _Amount(0.0076, _ELERING, _2026),
                _Amount(0.00439, "https://www.elering.ee/varustuskindluse-tasu", _2027),
            ),
        ),
        _vat(24, "https://www.emta.ee/node/336/chapter/10331/pdf"),
    )
)

_SLOVAKIA = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.LEVY,
            name="Systémové služby (TSS)",
            amounts=(
                _Amount(
                    0.0109796,
                    "https://data.urso.gov.sk/CISRES/Agenda.nsf/0/971AC1B41B518692C1258D5400329F43/$FILE/0067_2026_E.pdf",
                    _2026,
                ),
                _Amount(
                    0.0105,
                    "https://www.sepsas.sk/engine/wp-content/uploads/2026/12/0094_2027_E.pdf.pdf",
                    _2027,
                    _END_2027,
                ),
            ),
        ),
        _Fee(kind=Kind.LEVY, name="Prevádzkovanie systému (TPS)"),
        _Fee(
            kind=Kind.LEVY,
            name="Národný jadrový fond",
            amounts=(_Amount(0.00327, "https://static.slov-lex.sk/pdf/SK/ZZ/2019/21/ZZ_2019_21_20260429.pdf"),),
        ),
        _vat(19, "https://static.slov-lex.sk/static/SK/ZZ/2004/222/20270101.html"),
    )
)

_CZECHIA = _Market(
    currency="CZK",
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(kind=Kind.ENERGY_TAX, name="Daň z elektřiny"),
        _Fee(
            kind=Kind.LEVY,
            name="Systémové služby",
            amounts=(
                _Amount(0.16424, "https://portal.gov.cz/vestniky/eeuaau7/1612558547.pdf", _2026),
                _Amount(0.12144, "https://eru.gov.cz/sites/default/files/obsah/prilohy/erv132026.pdf", _2027),
            ),
        ),
        _vat(21, "https://portal.gov.cz/informace/dan-z-pridane-hodnoty-INF-205"),
    ),
)

_PORTUGAL = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Imposto especial de consumo",
            amounts=(
                _Amount(
                    0.001,
                    "https://info.portaldasfinancas.gov.pt/pt/apoio_contribuinte/Folhetos_informativos/Documents/SFP-Taxas-2026.pdf",
                ),
            ),
        ),
        # 6 % on the first 200 kWh of a month up to 6.9 kVA, else 23 %
        _Fee(kind=Kind.VAT),
    )
)

_IRELAND = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.VAT,
            amounts=(
                _Amount(
                    9,
                    "https://www.revenue.ie/en/tax-professionals/documents/notes-for-guidance/vat/vat-guidance-notes-fa2025.pdf",
                    end=date(2030, 12, 31),
                ),
            ),
        ),
    )
)

_GREECE = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(kind=Kind.ENERGY_TAX, name="ΕΦΚ"),
        _Fee(kind=Kind.LEVY, name="ΕΤΜΕΑΡ"),
        _Fee(kind=Kind.LEVY, name="ΥΚΩ"),
        _vat(6, "https://ia37rg02wpsa01.blob.core.windows.net/fek/01/2024/20240100162.pdf"),
    )
)

_LATVIA = _Market(
    fees=(_MARGIN, _GRID_FEE, _vat(21, "https://likumi.lv/ta/id/253451-pievienotas-vertibas-nodokla-likums"))
)

_LITHUANIA = _Market(
    fees=(_MARGIN, _GRID_FEE, _Fee(kind=Kind.LEVY, name="VIAP"), _vat(21, "https://www.vmi.lt/evmi/pvm-tarifai"))
)

_HUNGARY = _Market(
    currency="HUF", fees=(_MARGIN, _GRID_FEE, _LEVY, _vat(27, "https://njt.jog.gov.hu/jogszabaly/2007-127-00-00"))
)

# Nearly every household has a regulated price there; no official source for the VAT could be read
_BULGARIA = _Market(fees=(_MARGIN, _GRID_FEE, _Fee(kind=Kind.VAT)))

_ANRE = "https://anre.ro/wp-content/uploads/2026"

_ROMANIA = _Market(
    currency="RON",
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(kind=Kind.ENERGY_TAX, name="Acciză"),
        # Levies, because a limited grid fee would replace the unlimited ones
        _Fee(
            kind=Kind.LEVY,
            name="Tarif de transport (TL)",
            amounts=(_Amount(0.04019, f"{_ANRE}/12/Ord-78-2026.pdf", _2027),),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Servicii de sistem",
            amounts=(_Amount(0.01272, f"{_ANRE}/12/Ord-60-2026.pdf", date(2026, 10, 1)),),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Contribuția pentru cogenerare",
            amounts=(
                _Amount(0.0145, f"{_ANRE}/08/Ord-49-2026.pdf", date(2026, 7, 1)),
                _Amount(0.0157, f"{_ANRE}/12/Ord-65-2026.pdf", date(2026, 11, 1)),
                _Amount(0.0122, f"{_ANRE}/12/Ord-72-2026.pdf", _2027),
            ),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Contribuția CfD",
            amounts=(_Amount(0.000182, f"{_ANRE}/12/Ord-80-2026.pdf", _2027),),
        ),
        _Fee(kind=Kind.LEVY, name="Certificate verzi"),
        _vat(
            21,
            "https://static.anaf.ro/static/10/Anaf/AsistentaContribuabili_r/Cotele_de_TVA_09.2025.pdf",
        ),
    ),
)

_SLOVENIA = _Market(
    fees=(
        _MARGIN,
        # The same nationwide, but in five blocks whose hours differ by season and year
        _GRID_FEE,
        _Fee(
            kind=Kind.ENERGY_TAX,
            name="Trošarina",
            amounts=(_Amount(0.00153, "https://pisrs.si/pregledPredpisa?id=URED8604"),),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Prispevek za energetsko učinkovitost",
            amounts=(_Amount(0.0008, "https://pisrs.si/pregledPredpisa?sop=2014-01-4042"),),
        ),
        _Fee(
            kind=Kind.LEVY,
            name="Prispevek za OVE",
            amounts=(_Amount(0.0034, "https://pisrs.si/api/uradni-list/objava/u20262702.pdf", _2027),),
        ),
        _vat(22, "https://pisrs.si/pregledPredpisa?id=ZAKO4701"),
    )
)

_CROATIA = _Market(
    fees=(
        _MARGIN,
        _GRID_FEE,
        _Fee(
            kind=Kind.LEVY,
            name="Naknada za OIE",
            amounts=(_Amount(0.013239, "https://narodne-novine.nn.hr/clanci/sluzbeni/2024_02_24_381.html"),),
        ),
        _vat(13, "https://sabor.hr/sites/default/files/uploads/sabor/2026-03-05/145501/PZ_274.pdf"),
    )
)

UNKNOWN_MARKET = _Market(fees=(_MARGIN, _GRID_FEE, _ENERGY_TAX, _LEVY, _Fee(kind=Kind.VAT)))
"""For a country nobody has looked up. No currency matters, since it has no amounts."""

MARKETS = {
    "AT": _AUSTRIA,
    "BE": _BELGIUM,
    "BG": _BULGARIA,
    "CH": _SWITZERLAND,
    "CZ": _CZECHIA,
    "DE": _GERMANY,
    "DK": _DENMARK,
    "EE": _ESTONIA,
    "ES": _SPAIN,
    "FI": _FINLAND,
    "FR": _FRANCE,
    "GR": _GREECE,
    "HR": _CROATIA,
    "HU": _HUNGARY,
    "IE": _IRELAND,
    "IT": _ITALY,
    "LT": _LITHUANIA,
    "LU": _LUXEMBOURG,
    "LV": _LATVIA,
    "NL": _NETHERLANDS,
    "NO": _NORWAY,
    "PL": _POLAND,
    "PT": _PORTUGAL,
    "RO": _ROMANIA,
    "SE": _SWEDEN,
    "SI": _SLOVENIA,
    "SK": _SLOVAKIA,
}

"""Day-ahead prices from the web API of the ENTSO-E Transparency Platform."""

from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
import math
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError
from custom_components.electricity_prices.api.exchange_service import others_wait
from custom_components.electricity_prices.api.http import async_get

if TYPE_CHECKING:
    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice

URL = "https://web-api.tp.entsoe.eu/api"
# It can take well over 10 seconds to answer, also to refuse
REQUEST_TIMEOUT = 60
# Where another service could deliver meanwhile
TIMEOUT_WITH_STAND_IN = 30
PRICE_DOCUMENT = "A44"
DAY_AHEAD = "A01"
MAIN_AUCTION = 1
NO_DATA = "999"
# Points that repeat the one before them are left out
VARIABLE_BLOCKS = "A03"
UNIT = "MWH"
HTTP_BAD_REQUEST = 400

# An answer has at most 100 series, and a day can have two
DAYS_PER_REQUEST = timedelta(days=40)
QUARTER_HOUR = timedelta(minutes=15)
RESOLUTIONS = {
    "PT15M": QUARTER_HOUR,
    "PT30M": timedelta(minutes=30),
    "PT60M": timedelta(hours=1),
    "PT1H": timedelta(hours=1),
}

AREAS = {
    "AT": "10YAT-APG------L",
    "BE": "10YBE----------2",
    "BG": "10YCA-BULGARIA-R",
    "CH": "10YCH-SWISSGRIDZ",
    "CZ": "10YCZ-CEPS-----N",
    "DE-LU": "10Y1001A1001A82H",
    "DK1": "10YDK-1--------W",
    "DK2": "10YDK-2--------M",
    "EE": "10Y1001A1001A39I",
    "ES": "10YES-REE------0",
    "FI": "10YFI-1--------U",
    "FR": "10YFR-RTE------C",
    "GR": "10YGR-HTSO-----Y",
    "HR": "10YHR-HEP------M",
    "HU": "10YHU-MAVIR----U",
    "IE-SEM": "10Y1001A1001A59C",
    "IT-Calabria": "10Y1001C--00096J",
    "IT-Centre-North": "10Y1001A1001A70O",
    "IT-Centre-South": "10Y1001A1001A71M",
    "IT-North": "10Y1001A1001A73I",
    "IT-Sardinia": "10Y1001A1001A74G",
    "IT-Sicily": "10Y1001A1001A75E",
    "IT-South": "10Y1001A1001A788",
    "LT": "10YLT-1001A0008Q",
    "LV": "10YLV-1001A00074",
    "NL": "10YNL----------L",
    "NO1": "10YNO-1--------2",
    "NO2": "10YNO-2--------T",
    "NO3": "10YNO-3--------J",
    "NO4": "10YNO-4--------9",
    "NO5": "10Y1001A1001A48H",
    "PL": "10YPL-AREA-----S",
    "PT": "10YPT-REN------W",
    "RO": "10YRO-TEL------P",
    "SE1": "10Y1001A1001A44P",
    "SE2": "10Y1001A1001A45N",
    "SE3": "10Y1001A1001A46L",
    "SE4": "10Y1001A1001A47J",
    "SI": "10YSI-ELES-----O",
    "SK": "10YSK-SEPS-----K",
}
"""The energy identification code of each bidding zone."""


async def async_get_entsoe_prices(
    session: aiohttp.ClientSession,
    user_agent: str,
    token: str,
    zone: ElectricityPricesZone,
    start: datetime,
    end: datetime,
) -> dict[str, list[SpotPrice]]:
    """Return the prices of a zone from start (inclusive) to end (exclusive), by the currency they are in."""
    local = ZoneInfo(zone.timezone)
    first = start.astimezone(local).date()
    last = (end - timedelta(microseconds=1)).astimezone(local).date()
    result: dict[str, list[SpotPrice]] = defaultdict(list)
    while first <= last:
        following = min(first + DAYS_PER_REQUEST, last + timedelta(days=1))
        body = await async_get(
            session,
            URL,
            user_agent=user_agent,
            timeout=TIMEOUT_WITH_STAND_IN if others_wait.get() else REQUEST_TIMEOUT,
            token=("securityToken", token),
            # The reason of a refusal is in its body
            readable=HTTP_BAD_REQUEST,
            params={
                "documentType": PRICE_DOCUMENT,
                "contract_MarketAgreement.type": DAY_AHEAD,
                "in_Domain": AREAS[zone.code],
                "out_Domain": AREAS[zone.code],
                "periodStart": _parameter(datetime.combine(first, time(), local)),
                "periodEnd": _parameter(datetime.combine(following, time(), local)),
            },
        )
        # An answer holds whole market days, which can reach into the next request
        since = max(start, datetime.combine(first, time(), local))
        until = min(end, datetime.combine(following, time(), local))
        for currency, prices in parse_prices(body).items():
            result[currency] += [price for price in prices if since <= price[0] < until]
        first = following
    return dict(result)


def parse_prices(body: str) -> dict[str, list[SpotPrice]]:
    """
    Translate an answer: one price for each moment, by currency.

    Only the main auction of a zone counts. Another one can be published hours earlier, and its prices would stay. The
    main auction can be there in several resolutions, of which the finest counts.
    """
    try:
        root = _parse_document(body)
        if _name(root) == "Acknowledgement_MarketDocument":
            return _no_prices(root)
        auctions = [series for series in root.findall("{*}TimeSeries") if _is_main_auction(series)]
        entries = sorted((entry for series in auctions for entry in _parse_series(series)), key=lambda entry: entry[0])
    except (ET.ParseError, KeyError, TypeError, ValueError) as error:
        msg = f"ENTSO-E sent an answer in an unknown form: {error!r}"
        raise ElectricityPricesApiClientTransientError(msg) from error

    result: dict[str, list[SpotPrice]] = defaultdict(list)
    taken: set[datetime] = set()
    for length, currency, start, price in entries:
        quarters = {start + QUARTER_HOUR * index for index in range(length // QUARTER_HOUR)}
        if not quarters & taken:
            taken |= quarters
            result[currency].append((start, start + length, price))
    return dict(result)


def _is_main_auction(series: ET.Element) -> bool:
    """Return whether prices are those of the day-ahead auction that sets the price of the zone."""
    return (series.findtext("{*}contract_MarketAgreement.type") or DAY_AHEAD) == DAY_AHEAD and int(
        series.findtext("{*}classificationSequence_AttributeInstanceComponent.position") or MAIN_AUCTION
    ) == MAIN_AUCTION


def _parse_document(body: str) -> ET.Element:
    """Return the root of an answer."""
    # Without a document type declaration, there are no entities that could expand or read files
    if "<!DOCTYPE" in body:
        msg = "unexpected document type declaration"
        raise ValueError(msg)
    root = ET.fromstring(body)  # noqa: S314 - see above
    if _name(root) not in ("Acknowledgement_MarketDocument", "Publication_MarketDocument"):
        msg = f"unexpected document {_name(root)}"
        raise ValueError(msg)
    return root


def _no_prices(acknowledgement: ET.Element) -> dict[str, list[SpotPrice]]:
    """Return nothing where there are no prices, and raise the reason of a refusal."""
    if acknowledgement.findtext("{*}Reason/{*}code") == NO_DATA:
        return {}
    msg = f"ENTSO-E refused the request: {acknowledgement.findtext('{*}Reason/{*}text')}"
    raise ElectricityPricesApiClientTransientError(msg)


def _parse_series(series: ET.Element) -> list[tuple[timedelta, str, datetime, float]]:
    """Return the prices of one auction: the length of an interval, the currency, the start and the price."""
    unit = _text(series, "price_Measure_Unit.name")
    if unit != UNIT:
        msg = f"prices per {unit}"
        raise ValueError(msg)
    currency = _text(series, "currency_Unit.name")
    repeats = series.findtext("{*}curveType") == VARIABLE_BLOCKS

    result = []
    for period in series.findall("{*}Period"):
        length = RESOLUTIONS[_text(period, "resolution")]
        start = _moment(_text(period, "timeInterval/{*}start"))
        end = _moment(_text(period, "timeInterval/{*}end"))
        points = {
            int(_text(point, "position")): float(_text(point, "price.amount")) for point in period.findall("{*}Point")
        }
        price = None
        for position in range(1, (end - start) // length + 1):
            price = points.get(position, price if repeats else None)
            if price is not None:
                if not math.isfinite(price):
                    msg = f"price {price}"
                    raise ValueError(msg)
                result.append((length, currency, start + length * (position - 1), price))
    return result


def _name(element: ET.Element) -> str:
    """Return the tag of an element without its namespace, which has a version in it."""
    return element.tag.rpartition("}")[2]


def _text(element: ET.Element, path: str) -> str:
    """Return the text of a child that has to be there."""
    text = element.findtext(f"{{*}}{path}")
    if not text:
        raise KeyError(path)
    return text


def _moment(text: str) -> datetime:
    """Return a time of an answer, which is always UTC."""
    return datetime.fromisoformat(text).astimezone(UTC)


def _parameter(moment: datetime) -> str:
    """Return a time in the form a request has it in."""
    return moment.astimezone(UTC).strftime("%Y%m%d%H%M")

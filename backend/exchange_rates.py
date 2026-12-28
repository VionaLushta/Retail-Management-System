"""Backend-only ECB GBP/EUR display rate with a short, shared cache."""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import ssl
from time import monotonic
from urllib.request import Request, urlopen
from xml.etree import ElementTree
import truststore

ECB_DAILY_XML = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
RATE_QUANTUM = Decimal('0.00000001')
_CACHE_TTL_SECONDS = 1800
_cache = None


class ExchangeRateUnavailable(RuntimeError):
    pass


def _download():
    request = Request(ECB_DAILY_XML, headers={'Accept': 'application/xml', 'User-Agent': 'RetailStudio/1.0'})
    # Use Windows' trusted root store. The standard Python bundle on this host
    # does not contain its enterprise roots, so a direct default-context request
    # fails TLS verification even for the real ECB endpoint.
    context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    with urlopen(request, context=context, timeout=5) as response:
        if response.geturl() != ECB_DAILY_XML:
            raise ExchangeRateUnavailable()
        raw = response.read(131073)
    if len(raw) > 131072:
        raise ExchangeRateUnavailable()
    try:
        root = ElementTree.fromstring(raw)
        cubes = [element for element in root.iter() if element.tag.endswith('Cube')]
        day = next(date.fromisoformat(element.attrib['time']) for element in cubes if 'time' in element.attrib)
        gbp_per_eur = Decimal(next(element.attrib['rate'] for element in cubes
                                   if element.attrib.get('currency') == 'GBP'))
        if not gbp_per_eur.is_finite() or gbp_per_eur <= 0:
            raise ValueError
        eur_per_gbp = (Decimal(1) / gbp_per_eur).quantize(RATE_QUANTUM, rounding=ROUND_HALF_UP)
    except (ElementTree.ParseError, StopIteration, KeyError, ValueError, InvalidOperation, ArithmeticError) as exc:
        raise ExchangeRateUnavailable() from exc
    today = datetime.now(timezone.utc).date()
    if day > today or (today - day).days > 7:
        raise ExchangeRateUnavailable()
    return eur_per_gbp, day


def gbp_to_eur_rate(*, force_refresh=False):
    """Return (EUR per GBP, ECB observation date); fail closed if ECB is unavailable."""
    global _cache
    now = monotonic()
    if not force_refresh and _cache and now - _cache[0] < _CACHE_TTL_SECONDS:
        return _cache[1], _cache[2]
    try:
        rate, observed = _download()
    except Exception as exc:
        if isinstance(exc, ExchangeRateUnavailable):
            raise
        raise ExchangeRateUnavailable() from exc
    _cache = (now, rate, observed)
    return rate, observed


def reset_cache():
    global _cache
    _cache = None

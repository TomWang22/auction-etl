from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from urllib.error import URLError
from urllib.request import Request, urlopen


FRANKFURTER_URL = (
    "https://api.frankfurter.dev/v1/{when}"
    "?base={base}&symbols={quote}"
)

# Process-wide Frankfurter memo so Acquisition/Spend cold loads share rates
# instead of re-hitting the network for the same (currency, day) pairs.
_RATE_CACHE: dict[tuple[str, str, str], FxQuote] = {}


@dataclass(frozen=True, slots=True)
class FxQuote:
    base: str
    quote: str
    rate: Decimal
    rate_date: date
    source: str


def clear_rate_cache() -> None:
    """Drop process FX memo (tests / forced refresh)."""

    _RATE_CACHE.clear()


def latest_rate(
    base: str,
    quote: str = "USD",
    *,
    timeout: float = 15.0,
) -> FxQuote:
    return rate_on(
        base,
        date.today(),
        quote,
        timeout=timeout,
        when="latest",
    )


def rate_on(
    base: str,
    on: date,
    quote: str = "USD",
    *,
    timeout: float = 15.0,
    when: str = "",
) -> FxQuote:
    """Dollars per one unit of ``base`` on ``on``.

    ``when`` defaults to that date. ``latest`` asks for the current rate.
    """

    base = base.upper()
    quote = quote.upper()
    if base == quote:
        return FxQuote(
            base=base,
            quote=quote,
            rate=Decimal("1"),
            rate_date=on,
            source="identity",
        )

    when_key = when or on.isoformat()
    cache_key = (base, quote, when_key)
    cached = _RATE_CACHE.get(cache_key)
    if cached is not None:
        return cached

    url = FRANKFURTER_URL.format(
        when=when_key,
        base=base,
        quote=quote,
    )
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "auction-etl/0.1",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except (OSError, URLError, ValueError) as exc:
        raise RuntimeError(
            f"Unable to retrieve {base}/{quote} exchange rate."
        ) from exc

    try:
        rate = Decimal(str(payload["rates"][quote]))
        rate_date = date.fromisoformat(payload["date"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(
            f"Invalid FX response for {base}/{quote}."
        ) from exc

    quote_row = FxQuote(
        base=base,
        quote=quote,
        rate=rate,
        rate_date=rate_date,
        source="Frankfurter / ECB reference rate",
    )
    _RATE_CACHE[cache_key] = quote_row
    return quote_row

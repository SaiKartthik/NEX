"""Compare published NSE market caps in crore, without using price returns as a proxy."""
import calendar
import csv
from datetime import date, timedelta
from functools import lru_cache
from urllib.error import HTTPError
from zipfile import BadZipFile

from tabs.market_leaders.market import market_caps
from tabs.opportunities.opportunities import analysis_date
from tabs.opportunities.reference_data import CAP_SOURCE, fetch_market_caps

PERIODS = ('1d', '1w', '1m', '3m', '6m', '12m', '60m')


def target_date(end, period):
    if period in ('1d', '1w'):
        return end - timedelta(days=1 if period == '1d' else 7)
    # Clamp to month end, including leap years.
    year, month = divmod(end.year * 12 + end.month - 1 - int(period[:-1]), 12)
    return date(year, month + 1, min(end.day, calendar.monthrange(year, month + 1)[1]))


@lru_cache(maxsize=16)
def historical_report(target):
    # Only missing archives permit rollback. Other failures are retried on refresh.
    for offset in range(8):
        day = target - timedelta(days=offset)
        try:
            prices = {}
            values = fetch_market_caps(day.isoformat(), all_series=True, prices=prices)
        except HTTPError as error:
            error.close()
            if error.code in (404, 410):
                continue
            raise
        if not values and not prices:
            raise ValueError('Empty NSE report')
        return day, values, prices
    raise ValueError('Comparison report missing')


def compare(period):
    latest = market_caps()
    if not latest['asOf'] or not latest['values']:
        return {'error': 'NSE market capitalization is unavailable. Refresh to retry.'}
    end = date.fromisoformat(latest['asOf'])
    target = target_date(end, period)
    try:
        start, previous, earlier_prices = historical_report(target)
    except (OSError, ValueError, KeyError, BadZipFile, csv.Error):
        start, previous, earlier_prices = None, {}, {}

    rows = []
    for key, current in latest['values'].items():
        # Never substitute a different trading series or treat missing history as zero.
        symbol, series = key.rsplit('|', 1)
        prior = previous.get(key)
        change = (current - prior) / prior * 100 if prior else None
        price = latest.get('prices', {}).get(key)
        earlier_price = earlier_prices.get(key)
        price_change = (price - earlier_price) / earlier_price * 100 if price and earlier_price else None
        rows.append(dict(symbol=symbol, series=series, current=current, prior=prior, change=change,
                         price=price, priceChange=price_change))
    return dict(rows=rows, asOf=end.isoformat(), target=target.isoformat(),
                fromDate=start.isoformat() if start and previous else None,
                priceFromDate=start.isoformat() if start and earlier_prices else None,
                saved=end < analysis_date(), source=f'{CAP_SOURCE}PR{end:%d%m%y}.zip',
                priorSource=f'{CAP_SOURCE}PR{start:%d%m%y}.zip' if start else None)

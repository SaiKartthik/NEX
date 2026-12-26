"""NSE market leaders and equity directory."""
import csv
import io
import json
import math
import re
import threading
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import quote

from common.json_cache import read_json_cache, write_json_cache
from common.paths import DATA

FEED = 'https://www.nseindia.com/api/live-analysis-variations?index=gainers'
SOURCE = 'https://www.nseindia.com/market-data/top-gainers-loosers'
HIGH_SOURCE = 'https://www.nseindia.in/market-data/52-week-high-equity-market'
GROUPS = {'allSec': 'All NSE securities', 'NIFTY': 'Nifty 50', 'BANKNIFTY': 'Bank Nifty', 'NIFTYNEXT50': 'Nifty Next 50', 'FOSec': 'F&O securities'}
LOCK = threading.Lock()
LAST_ATTEMPT = 0
DIRECTORY_URL = 'https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv'
DIRECTORY_LOCK = threading.Lock()


def parse_directory(text):
    rows = []
    for raw in csv.DictReader(io.StringIO(text.lstrip('\ufeff'))):
        row = {k.strip(): v.strip() for k, v in raw.items() if k and v}
        if row.get('SYMBOL') and row.get('NAME OF COMPANY'):
            rows.append(dict(symbol=row['SYMBOL'], name=row['NAME OF COMPANY'],
                             series=row.get('SERIES', ''), isin=row.get('ISIN NUMBER', '')))
    if not rows:
        raise ValueError('NSE company directory contained no usable entries.')
    return rows


def search_stocks(query):
    query = query.strip()
    if not 2 <= len(query) <= 80:
        raise ValueError('Enter between 2 and 80 characters of a company name or symbol.')
    path = DATA / 'companies.json'
    warning = None
    with DIRECTORY_LOCK:
        directory, modified = None, 0
        try:
            directory, modified = read_json_cache(path)
        except (OSError, ValueError):
            pass
        if not directory or time.time() - modified > 86400:
            try:
                with urlopen(Request(DIRECTORY_URL, headers={'User-Agent': 'NSE-Research-Local/1.0'}), timeout=15) as response:
                    directory = dict(rows=parse_directory(response.read().decode('utf-8-sig')),
                                     fetchedAt=datetime.now(timezone.utc).isoformat())
                write_json_cache(path, directory)
            except (OSError, ValueError) as error:
                if not directory:
                    raise ValueError('NSE company directory unavailable. Please retry later.') from error
                warning = 'Directory refresh failed. Searching the last saved company directory.'
    terms = query.casefold().split()
    results = [dict(row) for row in directory['rows']
               if all(term in (row['symbol'] + ' ' + row['name']).casefold() for term in terms)]
    results.sort(key=lambda row: (row['symbol'].casefold() != query.casefold(),
                                 not row['symbol'].casefold().startswith(query.casefold()), row['name']))
    snapshot = read_cache() or {}
    quotes = {}
    for group in snapshot.get('groups', {}).values():
        for row in group.get('rows', []):
            quotes[row['symbol']] = dict(price=row['price'], gain=row['gain'], asOf=group.get('asOf'))
    for row in results[:30]:
        row['quote'] = quotes.get(row['symbol'])
        row['url'] = 'https://www.nseindia.com/get-quotes/equity?symbol=' + quote(row['symbol'], safe='')
    return dict(results=results[:30], total=len(results), source=DIRECTORY_URL,
                fetchedAt=directory['fetchedAt'], warning=warning)


def number(value):
    try:
        result = float(str(value).replace(',', '').replace('%', '').strip())
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def normalize(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('allSec', {}).get('data'), list):
        raise ValueError('NSE returned an unexpected response.')
    groups = {}
    for key, label in GROUPS.items():
        group = payload.get(key, {})
        rows = []
        for row in group.get('data', []):
            price, previous = number(row.get('ltp')), number(row.get('prev_price'))
            if not row.get('symbol') or price is None or not previous or price <= 0:
                continue
            gain = (price / previous - 1) * 100
            if gain <= 0:
                continue
            rows.append(dict(symbol=str(row['symbol']), series=str(row.get('series', '')), price=price,
                             previous=previous, change=price-previous, gain=gain,
                             volume=str(row.get('trade_quantity', '—')), turnover=str(row.get('turnover', '—')),
                             high=number(row.get('high_price')), low=number(row.get('low_price'))))
        rows.sort(key=lambda row: (-row['gain'], row['symbol']))
        groups[key] = dict(label=label, asOf=group.get('timestamp'), rows=rows)
    return dict(groups=groups, fetchedAt=datetime.now(timezone.utc).isoformat(), source=SOURCE,
                cached=False, warning=None)


def read_cache():
    try:
        return read_json_cache(DATA / 'gainers.json')[0]
    except (OSError, ValueError):
        return None


def gainers():
    global LAST_ATTEMPT
    with LOCK:
        cached = read_cache()
        if time.monotonic() - LAST_ATTEMPT < 60 and cached:
            return dict(cached, cached=True)
        LAST_ATTEMPT = time.monotonic()
        try:
            request = Request(FEED, headers={'Accept': 'application/json', 'User-Agent': 'NSE-Research-Local/1.0'})
            with urlopen(request, timeout=15) as response:
                snapshot = normalize(json.load(response))
            write_json_cache(DATA / 'gainers.json', snapshot)
            return snapshot
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as error:
            message = f'NSE feed unavailable ({type(error).__name__}).'
            if cached:
                return dict(cached, cached=True, warning=message + ' Showing the last saved snapshot.')
            raise ValueError(message + ' Retry later or open the NSE source page.') from error


def import_highs(text, as_of):
    try:
        datetime.strptime(as_of, '%Y-%m-%d')
    except ValueError as error:
        raise ValueError('Enter the trading date shown on your NSE CSV.') from error
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    def key(value):
        return re.sub(r'[^a-z0-9%]', '', value.lower())
    rows = []
    for raw in reader:
        values = {key(k): v for k, v in raw.items() if k}
        def get(*names):
            return next((values[name] for name in names if name in values), None)
        symbol = get('symbol', 'securitysymbol')
        price = number(get('ltp', 'lasttradedprice', 'lastprice'))
        if not symbol or price is None or price <= 0:
            continue
        rows.append(dict(symbol=symbol.strip(), series=get('series') or '', price=price,
                         gain=number(get('%chng', '%change', 'pchange', 'perchange')),
                         high=number(get('new52whprice', 'new52weekhigh', '52weekhigh', 'newhigh', 'new52whighprice')),
                         previousHigh=number(get('prevhigh', 'previoushigh')), volume=get('volume', 'totaltradedquantity') or '—',
                         turnover=get('value', 'turnover') or '—'))
    if not rows:
        raise ValueError('No usable rows. Expected an NSE 52-week-high CSV with Symbol and LTP columns.')
    rows.sort(key=lambda row: (-(row['gain'] if row['gain'] is not None else -float('inf')), row['symbol']))
    return dict(rows=rows, asOf=as_of, source=HIGH_SOURCE, imported=True)

"""NSE market leaders and equity directory."""
import csv
import io
import json
import math
import re
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import quote

from common.json_cache import read_json_cache, write_json_cache
from common.paths import DATA

FEED = 'https://www.nseindia.com/api/live-analysis-variations?index=gainers'
SOURCE = 'https://www.nseindia.com/market-data/top-gainers-loosers'
INDEX_FEED = 'https://www.nseindia.com/api/allIndices'
INDEX_NAMES = {'NIFTY 50': 'nifty50', 'NIFTY BANK': 'banknifty'}
INDEX_LOCK = threading.Lock()
INDEX_LAST_ATTEMPT = float('-inf')
INDEX_WARNING = 'NSE index quotes are temporarily unavailable.'
CAP_LOCK = threading.Lock()
CAP_LAST_ATTEMPT = float('-inf')
HIGH_SOURCE = 'https://www.nseindia.in/market-data/52-week-high-equity-market'
HIGH_CSV = 'https://nsearchives.nseindia.com/content/CM_52_wk_High_low_{:%d%m%Y}.csv'
HIGH_LOCK = threading.Lock()
HIGH_LAST_ATTEMPT = float('-inf')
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


def normalize_indices(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('data'), list):
        raise ValueError('Unexpected NSE index feed.')
    quotes = {}
    for row in payload['data']:
        if not isinstance(row, dict):
            continue
        key = INDEX_NAMES.get(str(row.get('indexSymbol') or row.get('index')).upper())
        level = number(row.get('last'))
        if key and level is not None and level > 0:
            quotes[key] = dict(level=level, change=number(row.get('percentChange')))
    if len(quotes) != len(INDEX_NAMES):
        raise ValueError('NSE index feed is missing a benchmark quote.')
    return dict(quotes=quotes, asOf=payload.get('timestamp'), warning=None)


def index_quotes():
    """Fetch both benchmark levels together and retain the last good snapshot."""
    global INDEX_LAST_ATTEMPT
    path = DATA / 'index-quotes.json'
    with INDEX_LOCK:
        try:
            saved, modified = read_json_cache(path)
        except (OSError, ValueError):
            saved, modified = None, 0
        if saved and time.time() - modified < 60:
            return saved
        if time.monotonic() - INDEX_LAST_ATTEMPT >= 60:
            INDEX_LAST_ATTEMPT = time.monotonic()
            try:
                request = Request(INDEX_FEED, headers={'Accept': 'application/json',
                                                      'User-Agent': 'NSE-Research-Local/1.0'})
                with urlopen(request, timeout=8) as response:
                    snapshot = normalize_indices(json.load(response))
            except (OSError, ValueError):
                pass
            else:
                try:
                    write_json_cache(path, snapshot)
                except OSError:
                    # The quote is still valid if the local cache cannot be written.
                    pass
                return snapshot
        if saved:
            return dict(saved, warning='Showing the last saved NSE index quotes.')
        return dict(quotes={}, asOf=None, warning=INDEX_WARNING)


def market_caps():
    """Share the newest available NSE end-of-day cap report across both market views."""
    from tabs.opportunities.opportunities import analysis_date
    from tabs.opportunities.reference_data import fetch_market_caps

    global CAP_LAST_ATTEMPT
    path = DATA / 'market-overview-caps.json'
    today = analysis_date()
    with CAP_LOCK:
        try:
            saved, _ = read_json_cache(path)
        except (OSError, ValueError):
            saved = None
        if saved and saved.get('prices') and saved['asOf'] == today.isoformat():
            return saved
        if time.monotonic() - CAP_LAST_ATTEMPT >= 60:
            CAP_LAST_ATTEMPT = time.monotonic()
            for offset in range(8):
                day = today - timedelta(days=offset)
                date_text = day.isoformat()
                if saved and (date_text < saved['asOf'] or (date_text == saved['asOf'] and saved.get('prices'))):
                    break
                try:
                    prices = {}
                    values = fetch_market_caps(date_text, all_series=True, prices=prices)
                except HTTPError as error:
                    error.close()
                    if error.code in (404, 410):
                        continue
                    break
                except (OSError, ValueError, KeyError, zipfile.BadZipFile, csv.Error):
                    break
                if values:
                    report = dict(values=values, asOf=date_text, prices=prices)
                    try:
                        write_json_cache(path, report)
                    except OSError:
                        pass
                    return report
        return saved or dict(values={}, asOf=None)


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


def saved_market_snapshots(stale_seconds):
    """Read the shared snapshots without starting upstream requests per viewer."""
    snapshots = {}
    for name, filename in (('quotes', 'index-quotes.json'), ('gainers', 'gainers.json')):
        try:
            saved, modified = read_json_cache(DATA / filename)
        except (OSError, ValueError):
            continue
        if time.time() - modified >= stale_seconds:
            saved['warning'] = 'Showing the last saved NSE snapshot.'
        snapshots[name] = saved
    return snapshots


def gainers():
    global LAST_ATTEMPT
    with LOCK:
        cached = read_cache()
        if time.monotonic() - LAST_ATTEMPT < 60:
            if cached:
                return dict(cached, cached=True)
            raise ValueError('NSE gainers are temporarily unavailable. Try again in a minute.')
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


def report_highs(text, day):
    from tabs.opportunities.opportunities import download_day

    stream = io.StringIO(text)
    reader = csv.reader(stream)
    expected = day.strftime('%d-%b-%Y').casefold()
    if not any(row and row[0].strip().casefold() == 'effective for ' + expected
               for row in (next(reader, []), next(reader, []))):
        raise ValueError('NSE 52-week report date is missing or incorrect.')
    report = csv.DictReader(stream)
    required = {'SYMBOL', 'SERIES', 'Adjusted_52_Week_High', '52_Week_High_Date'}
    if not required.issubset(report.fieldnames or ()):
        raise ValueError('NSE 52-week report columns have changed.')
    dated_highs = []
    for row in report:
        symbol = (row['SYMBOL'] or '').strip()
        high = number(row['Adjusted_52_Week_High'])
        if not symbol or row['SERIES'] != 'EQ' or high is None or high <= 0:
            continue
        try:
            high_day = datetime.strptime((row['52_Week_High_Date'] or '').strip(), '%d-%b-%Y').date()
        except ValueError:
            continue
        if high_day <= day:
            dated_highs.append((high_day, symbol, high))
    latest = max((high_day for high_day, _, _ in dated_highs), default=None)
    if latest is None:
        return None, []
    try:
        daily_report = download_day(latest, allow_network=False)
    except (OSError, ValueError):
        daily_report = None
    quotes = {}
    if daily_report:
        for row in csv.DictReader(io.StringIO(daily_report)):
            if row.get('TradDt') == latest.isoformat() and row.get('SctySrs') == 'EQ':
                quotes[row.get('TckrSymb')] = row
    rows = []
    for high_day, symbol, high in dated_highs:
        if high_day != latest:
            continue
        quote = quotes.get(symbol, {})
        close = number(quote.get('ClsPric'))
        previous = number(quote.get('PrvsClsgPric'))
        rows.append(dict(symbol=symbol, series='EQ', price=close,
                         gain=(close / previous - 1) * 100 if close is not None and previous else None,
                         high=high, volume=number(quote.get('TtlTradgVol')), turnover=number(quote.get('TtlTrfVal'))))
    rows.sort(key=lambda row: (row['gain'] is None, -(row['gain'] or 0), row['symbol']))
    return latest, rows


def highs():
    from tabs.opportunities.opportunities import analysis_date

    global HIGH_LAST_ATTEMPT
    path = DATA / '52-week-highs.json'
    with HIGH_LOCK:
        try:
            cached = read_json_cache(path)[0]
            if 'reportDate' not in cached:
                cached = None
        except (OSError, ValueError):
            cached = None
        now = time.monotonic()
        if now - HIGH_LAST_ATTEMPT < 60:
            if cached is not None:
                return cached
            raise ValueError('NSE 52-week highs are temporarily unavailable. Try again in a minute.')
        HIGH_LAST_ATTEMPT = now
        try:
            today = analysis_date()
            for offset in range(8):
                day = today - timedelta(days=offset)
                source = HIGH_CSV.format(day)
                try:
                    request = Request(source, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'text/csv'})
                    with urlopen(request, timeout=6) as response:
                        content = response.read(2_000_001)
                except HTTPError as error:
                    error.close()
                    if error.code in (404, 410):
                        continue
                    raise
                if len(content) > 2_000_000:
                    raise ValueError('NSE 52-week report is too large.')
                latest, rows = report_highs(content.decode('utf-8-sig'), day)
                snapshot = dict(rows=rows, asOf=latest.isoformat() if latest else None,
                                reportDate=day.isoformat(), source=source, warning=None,
                                fetchedAt=datetime.now(timezone.utc).isoformat())
                write_json_cache(path, snapshot)
                return snapshot
        except (OSError, ValueError, csv.Error):
            pass
        if cached is not None:
            return dict(cached, warning='NSE could not refresh the CSV. Showing the last saved report.')
        raise ValueError('The latest NSE 52-week CSV is unavailable. Try again in a minute.')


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

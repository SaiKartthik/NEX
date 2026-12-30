"""Fetch official NSE benchmark index history independently of stock Bhavcopies."""
import json
import math
import re
import threading
import time
from datetime import datetime, timedelta
from urllib.parse import urlencode

from common.json_cache import read_json_cache, write_json_cache
from common.paths import DATA
from tabs.opportunities.opportunities import IST
from tabs.stock_show.sources import fetch

ENDPOINT = 'https://www.nseindia.com/api/historicalOR/indicesHistory'
INDICES = {
    'NIFTY50': ('Nifty 50', 'NIFTY 50', 'nifty50'),
    'BANKNIFTY': ('Bank Nifty', 'NIFTY BANK', 'banknifty'),
}
ALIASES = {'NIFTY': 'NIFTY50', 'NIFTYB': 'BANKNIFTY', 'NIFTYBANK': 'BANKNIFTY'}
LOCKS = {key: threading.Lock() for key in INDICES}
FAILED_AT = {}
HISTORY_DAYS = 365
REQUEST_DAYS = 90
FRESH_SECONDS = 900


def index_key(symbol):
    key = re.sub(r'[\s_-]+', '', symbol.upper())
    key = ALIASES.get(key, key)
    return key if key in INDICES else None


def download(index, start, end):
    query = urlencode({'indexType': index, 'from': start.strftime('%d-%m-%Y'), 'to': end.strftime('%d-%m-%Y')})
    result = {}
    for row in json.loads(fetch(ENDPOINT + '?' + query))['data']:
        if row['EOD_INDEX_NAME'].upper() != index:
            continue
        # The NSE date is exchange-local. The companion UTC timestamp can be the previous day.
        session = datetime.strptime(row['EOD_TIMESTAMP'], '%d-%b-%Y').date()
        if not start <= session <= end:
            continue
        open_, high, low, close, volume = (float(row[field]) for field in (
            'EOD_OPEN_INDEX_VAL', 'EOD_HIGH_INDEX_VAL', 'EOD_LOW_INDEX_VAL', 'EOD_CLOSE_INDEX_VAL', 'HIT_TRADED_QTY'))
        if not all(math.isfinite(value) for value in (open_, high, low, close, volume)):
            continue
        if low <= 0 or not low <= min(open_, close) <= max(open_, close) <= high or volume < 0:
            continue
        day = session.isoformat()
        result[day] = dict(time=day, open=open_, high=high, low=low, close=close, volume=volume)
    return result


def download_history(index, start, end):
    """NSE can truncate long ranges. Request shorter, adjacent date windows."""
    history = {}
    cursor = start
    while cursor <= end:
        boundary = min(cursor + timedelta(days=REQUEST_DAYS - 1), end)
        history.update(download(index, cursor, boundary))
        cursor = boundary + timedelta(days=1)
    if not history:
        raise ValueError('NSE returned no usable index candles.')
    return history


def index_history(key, *, expected_session=None):
    label, index, slug = INDICES[key]
    path = DATA / f'chart-{slug}.json'
    with LOCKS[key]:
        try:
            payload, stamp = read_json_cache(path)
            saved = payload.get('bars', {})
        except (OSError, ValueError):
            saved, stamp = {}, 0
        if saved and (expected_session in saved or (expected_session is None and time.time() - stamp < FRESH_SECONDS)):
            return label, list(saved.values()), False
        if time.monotonic() - FAILED_AT.get(key, float('-inf')) >= 60:
            end = datetime.now(IST).date()
            start = end - timedelta(days=HISTORY_DAYS - 1)
            try:
                fetch_from = start if not saved else max(start, min(
                    datetime.fromisoformat(max(saved)).date(), end - timedelta(days=14)))
                updated = download_history(index, fetch_from, end)
            except (OSError, ValueError, KeyError, TypeError):
                FAILED_AT[key] = time.monotonic()
            else:
                FAILED_AT.pop(key, None)
                saved = {day: row for day, row in {**saved, **updated}.items() if day >= start.isoformat()}
                try:
                    write_json_cache(path, {'bars': saved})
                except OSError:
                    pass
                return label, list(saved.values()), False
        if saved:
            return label, list(saved.values()), True
        raise OSError('NSE index history is unavailable. Try again shortly.')

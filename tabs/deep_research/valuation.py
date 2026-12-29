"""Relative P/E screen using the company's own Screener peer panel."""
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache
from statistics import quantiles
from urllib.parse import unquote, urlsplit

from tabs.stock_research.research import BASE, fetch_html, numeric

_downloads = ThreadPoolExecutor(max_workers=3, thread_name_prefix='valuation')
_locks = [threading.Lock() for _ in range(16)]


def positive(value):
    return isinstance(value, (float, int)) and math.isfinite(value) and value > 0


def peer_valuation(data):
    metrics = data['metrics']
    pe = (metrics.get('Stock P/E') or metrics.get('P/E') or {}).get('value')
    result = {key: data.get(key) for key in ('symbol', 'source', 'asOf', 'fetchedAt', 'financialBasis')}
    result.update(pe=pe if positive(pe) else None, peers=[])
    if any('refresh failed' in message.lower() for message in data.get('warnings', [])):
        return dict(result, reason='Screener refresh failed. The saved snapshot is excluded from valuation.')

    peers = {key: row['pe'] for key, row in peer_rows(data).items()}
    result['peers'] = [dict(symbol=k, pe=v) for k, v in sorted(peers.items(), key=lambda pair: pair[1])]
    if not positive(pe):
        return dict(result, reason='A positive stock P/E is required for this comparison.')
    if len(peers) < 4:
        return dict(result, reason='At least four distinct peers with positive P/E ratios are required.')

    # Inclusive quartiles interpolate within the observed sample (PERCENTILE.INC).
    low, median, high = quantiles(peers.values(), n=4, method='inclusive')
    position = 'below' if pe < low else 'above' if pe > high else 'within'
    return dict(result, low=low, median=median, high=high, position=position,
                difference=(pe - median) / median * 100)


def peer_rows(data):
    """Ignore document links, duplicate issuers and the selected company."""
    peers = {}
    seen = {data.get('companyId')} if data.get('companyId') else set()
    for row in data.get('peers', []):
        if row.get('isTarget') or not positive(row.get('pe')) or row.get('companyId') in seen:
            continue
        link = urlsplit(row.get('url') or '')
        parts = link.path.strip('/').split('/')
        if link.hostname != 'www.screener.in' or len(parts) < 2 or parts[0] != 'company':
            continue
        key = unquote(parts[1]).upper()
        if key and key != data['symbol'].upper():
            peers[key] = row
            if row.get('companyId'):
                seen.add(row['companyId'])
    return peers


def parse_history(payload):
    """Join only observed dates. Never backfill today's earnings into past sessions."""
    series = {}
    for dataset in payload['datasets']:
        metric = dataset['metric']
        values = series[metric] = {}
        for point in dataset['values']:
            day = date.fromisoformat(point[0]).isoformat()
            value = numeric(point[1])
            if positive(value):
                values[day] = value
    prices, multiples = series['Price'], series['Price to Earning']
    rows = [[day, prices[day], multiples.get(day)] for day in sorted(prices)]
    if len(rows) < 2:
        raise ValueError('Insufficient price history')
    return rows


@lru_cache(maxsize=64)
def _history(company_id, consolidated, cache_window):
    url = (f'{BASE}/api/company/{company_id}/chart/?q=Price-Price%20to%20Earning'
           f'&days=365&consolidated={str(consolidated).lower()}')
    return parse_history(json.loads(fetch_html(url)))


def _download(company_id, consolidated):
    if not company_id or not str(company_id).isdigit():
        return None
    try:
        # Coalesce overlapping requests without blocking unrelated companies.
        with _locks[int(company_id) % len(_locks)]:
            return _history(company_id, consolidated, int(time.time() // 600))
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


def chart_history(data, with_peers):
    companies = {data['symbol']: (data.get('companyId'), data['financialBasis'] == 'Consolidated')}
    if with_peers:
        for symbol, peer in peer_rows(data).items():
            companies[symbol] = (peer.get('companyId'), '/consolidated/' in peer['url'])
    jobs = {symbol: _downloads.submit(_download, *args) for symbol, args in companies.items()}
    return {'symbol': data['symbol'], 'series': {key: job.result() for key, job in jobs.items()}}

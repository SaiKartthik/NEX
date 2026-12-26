"""Local NSE research dashboard. Python standard library only."""
import argparse
import csv
import io
import json
import math
import re
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import parse_qs, urlsplit, quote

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
DATA = ROOT / 'data'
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
        directory = None
        try:
            directory = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
        if not directory or time.time() - path.stat().st_mtime > 86400:
            try:
                with urlopen(Request(DIRECTORY_URL, headers={'User-Agent': 'NSE-Research-Local/1.0'}), timeout=15) as response:
                    directory = dict(rows=parse_directory(response.read().decode('utf-8-sig')),
                                     fetchedAt=datetime.now(timezone.utc).isoformat())
                DATA.mkdir(exist_ok=True)
                temporary = DATA / 'companies.tmp'
                temporary.write_text(json.dumps(directory), encoding='utf-8')
                temporary.replace(path)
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
        return json.loads((DATA / 'gainers.json').read_text(encoding='utf-8'))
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
            DATA.mkdir(exist_ok=True)
            temporary = DATA / 'gainers.tmp'
            temporary.write_text(json.dumps(snapshot, allow_nan=False), encoding='utf-8')
            temporary.replace(DATA / 'gainers.json')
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


class Handler(BaseHTTPRequestHandler):
    def send(self, status, content, mime='application/json; charset=utf-8'):
        body = content if isinstance(content, bytes) else json.dumps(content, allow_nan=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split('?')[0]
        if path in ('/api/research', '/api/research/deals'):
            from research import research, latest_deals, valid_symbol
            params = parse_qs(urlsplit(self.path).query)
            try:
                symbol = valid_symbol(params.get('symbol', [''])[0])
            except ValueError as error:
                return self.send(400, {'error': str(error)})
            try:
                self.send(200, latest_deals(symbol) if path.endswith('/deals') else research(symbol, params.get('refresh') == ['1']))
            except ValueError as error:
                self.send(502, {'error': str(error)})
        elif path == '/api/ipos':
            from ipo import get_ipos
            self.send(200, {k: v for k, v in get_ipos().items() if not k.startswith('_')})
        elif path == '/api/stocks/search':
            query = parse_qs(urlsplit(self.path).query).get('q', [''])[0]
            if not 2 <= len(query.strip()) <= 80:
                return self.send(400, {'error': 'Enter between 2 and 80 characters of a company name or symbol.'})
            try:
                self.send(200, search_stocks(query))
            except ValueError as error:
                self.send(502, {'error': str(error)})
        elif path == '/api/gainers':
            try:
                self.send(200, gainers())
            except ValueError as error:
                self.send(502, {'error': str(error)})
        elif path in ('/icon.png', '/favicon.ico'):
            self.send(200, (ROOT / 'icon.png').read_bytes(), 'image/png')
        elif path in ('/', '/app.js', '/ipo.js', '/research.js', '/pwa.js', '/style.css', '/manifest.webmanifest', '/service-worker.js'):
            name = 'index.html' if path == '/' else path[1:]
            mime = {'index.html': 'text/html', 'app.js': 'application/javascript', 'ipo.js': 'application/javascript', 'research.js': 'application/javascript', 'pwa.js': 'application/javascript', 'service-worker.js': 'application/javascript', 'manifest.webmanifest': 'application/manifest+json', 'style.css': 'text/css'}[name]
            self.send(200, (ROOT / 'static' / name).read_bytes(), mime + '; charset=utf-8')
        elif path == '/health':
            self.send(200, {'ok': True})
        else:
            self.send(404, {'error': 'Not found'})

    def do_POST(self):
        if self.path not in ('/api/import-highs', '/api/import-ipos'):
            return self.send(404, {'error': 'Not found'})
        try:
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + self.headers.get('Host', ''):
                return self.send(403, {'error': 'Cross-origin request rejected'})
            length = int(self.headers.get('Content-Length', 0))
            if length <= 0 or length > 2_000_000:
                return self.send(413, {'error': 'Choose a CSV smaller than 2 MB.'})
            payload = json.loads(self.rfile.read(length))
            if self.path == '/api/import-ipos':
                from ipo import import_csv
                self.send(200, import_csv(payload.get('csv', '')))
            else:
                self.send(200, import_highs(payload.get('csv', ''), payload.get('date', '')))
        except (ValueError, TypeError, csv.Error, AttributeError) as error:
            self.send(400, {'error': str(error)})


class LocalServer(ThreadingHTTPServer):
    # Avoid two Windows processes silently serving different app versions on one port.
    allow_reuse_address = False
    allow_reuse_port = False


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    try:
        server = LocalServer(('127.0.0.1', args.port), Handler)
    except OSError as error:
        if error.errno in (48, 98, 10048):
            parser.exit(1, f'Port {args.port} is already in use. Stop the earlier NEX server or run with --port another-number.\n')
        raise
    print(f'NEX is running at http://127.0.0.1:{args.port} (Ctrl+C to stop)', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

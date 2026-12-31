"""Assemble the NEX dashboard and route browser requests to each feature module."""
import argparse
import csv
import gzip
import hashlib
import importlib.util
import json
import sqlite3
import sys
import threading
import time
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

# The Windows portable Python runtime does not add the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.paths import ROOT
from common.config import CONFIG
from common.json_cache import prune_json_cache
from tabs.market_leaders import market

PANELS = ('market_leaders', 'opportunities', 'stock_show', 'stock_research', 'deep_research', 'chart', 'ipo_calendar')
JAVASCRIPT = 'application/javascript; charset=utf-8'
CSS = 'text/css; charset=utf-8'
PUBLIC_HOSTS = CONFIG.get('public_hosts', {})
ASSETS = {
    '/fonts/Geist.woff2': ('common/fonts/Geist.woff2', 'font/woff2'),
    '/fonts/Geist-Italic.woff2': ('common/fonts/Geist-Italic.woff2', 'font/woff2'),
    '/stock-show.js': ('tabs/stock_show/app.js', JAVASCRIPT),
    '/stock-show.css': ('tabs/stock_show/style.css', CSS),
    '/deep-research.js': ('tabs/deep_research/research.js', JAVASCRIPT),
    '/valuation.js': ('tabs/deep_research/valuation.js', JAVASCRIPT),
    '/deep-research.css': ('tabs/deep_research/style.css', CSS),
    '/sector-news.js': ('tabs/sector_news/news.js', JAVASCRIPT),
    '/sector-news.css': ('tabs/sector_news/style.css', CSS),
    '/chart.js': ('tabs/chart/chart.js', JAVASCRIPT),
    '/lightweight-charts.js': ('tabs/chart/vendor/lightweight-charts.js', JAVASCRIPT),
    '/chart.css': ('tabs/chart/chart.css', CSS),
    '/common.js': ('common/common.js', JAVASCRIPT),
    '/style.css': ('common/style.css', CSS),
    '/pwa.js': ('common/pwa.js', JAVASCRIPT),
    '/service-worker.js': ('common/service-worker.js', JAVASCRIPT),
    '/manifest.webmanifest': ('common/manifest.webmanifest', 'application/manifest+json'),
    '/app.js': ('tabs/market_leaders/app.js', JAVASCRIPT),
    '/market-flows.js': ('tabs/market_leaders/flows.js', JAVASCRIPT),
    '/market.css': ('tabs/market_leaders/style.css', CSS),
    '/opportunities.js': ('tabs/opportunities/opportunities.js', JAVASCRIPT),
    '/opportunities.css': ('tabs/opportunities/style.css', CSS),
    '/ipo.js': ('tabs/ipo_calendar/ipo.js', JAVASCRIPT),
    '/ipo.css': ('tabs/ipo_calendar/style.css', CSS),
    '/research.js': ('tabs/stock_research/research.js', JAVASCRIPT),
    '/research.css': ('tabs/stock_research/style.css', CSS),
    '/icon.png': ('common/icon.png', 'image/png'),
    '/icon.svg': ('common/icon.svg', 'image/svg+xml'),
    '/icon-192.png': ('common/icon-192.png', 'image/png'),
    '/favicon.ico': ('common/favicon.ico', 'image/vnd.microsoft.icon'),
}


def render_dashboard(host=None):
    shell = (ROOT / 'common/index.html').read_text(encoding='utf-8')
    canonical = f'<link rel="canonical" href="https://{host}/">' if host in PUBLIC_HOSTS else ''
    if host in PUBLIC_HOSTS and PUBLIC_HOSTS[host].get('beta'):
        shell = shell.replace('<title>NEX ', '<title>NEX Beta ', 1)
        shell = shell.replace('name="application-name" content="NEX"', 'name="application-name" content="NEX Beta"')
        shell = shell.replace('Explore NSE stock charts, market gainers, Nifty and Bank Nifty, sector news, and the IPO calendar in NEX.',
                              'NEX Beta is a preview of the NSE research dashboard, with stock charts, stock screening, and market history.')
    shell = shell.replace('<!-- NEX_CANONICAL -->', canonical)
    # Ship the shared layout with the HTML so it does not need a blocking stylesheet request.
    styles = (ROOT / 'common/style.css').read_text(encoding='utf-8')
    styles += '\n' + (ROOT / 'tabs/market_leaders/style.css').read_text(encoding='utf-8')
    def panel(name):
        return (ROOT / 'tabs' / name / 'panel.html').read_text(encoding='utf-8')

    workspace = (ROOT / 'tabs/opportunities/workspace.html').read_text(encoding='utf-8')
    workspace = workspace.replace('<!-- NEX_OPPORTUNITIES_VIEWS -->',
                                  '\n'.join((panel('opportunities'), panel('sector_news'))))
    panels = [workspace if name == 'opportunities' else panel(name) for name in PANELS]
    return shell.replace('<!-- NEX_STYLES -->', '<style>\n' + styles + '\n</style>').replace(
        '<!-- NEX_TABS -->', '\n'.join(panels)).encode('utf-8')


@lru_cache(maxsize=4)
def dashboard_response(host=None):
    """Build the public, static dashboard once per server process."""
    page = render_dashboard(host)
    compressed = gzip.compress(page, compresslevel=6, mtime=0)
    return page, compressed, 'W/"' + hashlib.sha256(page).hexdigest() + '"'


def accepts_gzip(header):
    """Respect an explicit gzip preference before using a wildcard."""
    preferences = {}
    for entry in header.split(','):
        encoding, *parameters = entry.strip().lower().split(';')
        for parameter in parameters:
            name, _, value = parameter.strip().partition('=')
            if name.strip() == 'q':
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0
                break
        else:
            quality = 1
        preferences[encoding.strip()] = quality
    return 0 < preferences.get('gzip', preferences.get('*', 0)) <= 1


class Handler(BaseHTTPRequestHandler):
    def send(self, status, content, mime='application/json; charset=utf-8', *, head=False):
        body = content if isinstance(content, bytes) else json.dumps(content, allow_nan=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def stream_event(self, event):
        self.wfile.write(json.dumps(event, allow_nan=False).encode('utf-8') + b'\n')
        self.wfile.flush()

    def send_dashboard(self, *, head=False):
        started = time.perf_counter()
        page, compressed, etag = dashboard_response(self.public_host())
        client_tags = [tag.strip().removeprefix('W/') for tag in self.headers.get('If-None-Match', '').split(',')]
        unchanged = '*' in client_tags or etag.removeprefix('W/') in client_tags
        encoded = accepts_gzip(self.headers.get('Accept-Encoding', ''))
        body = compressed if encoded else page
        self.send_response(304 if unchanged else 200)
        self.send_header('Cache-Control', 'public, no-cache')
        self.send_header('ETag', etag)
        self.send_header('Vary', 'Accept-Encoding')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if not unchanged:
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            if encoded:
                self.send_header('Content-Encoding', 'gzip')
        self.send_header('Server-Timing', f'nex;dur={(time.perf_counter() - started) * 1000:.2f}')
        self.end_headers()
        if not unchanged and not head:
            self.wfile.write(body)

    def public_host(self):
        host = self.headers.get('Host', '').lower()
        return host if host in PUBLIC_HOSTS else None

    def send_discovery(self, path, *, head=False):
        host = self.public_host()
        if path == '/robots.txt':
            sitemap = f'\nSitemap: https://{host}/sitemap.xml\n' if host else ''
            return self.send(200, ('User-agent: *\nAllow: /\nDisallow: /api/\n' + sitemap).encode(),
                             'text/plain; charset=utf-8', head=head)
        if not host:
            return self.send(404, {'error': 'Sitemap is available on the public site.'}, head=head)
        xml = (f'<?xml version="1.0" encoding="UTF-8"?>\n'
               f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
               f'<url><loc>https://{host}/</loc></url></urlset>\n')
        return self.send(200, xml.encode(), 'application/xml; charset=utf-8', head=head)

    def do_HEAD(self):
        path = urlsplit(self.path).path
        if path == '/':
            self.send_dashboard(head=True)
        elif path in ('/robots.txt', '/sitemap.xml'):
            self.send_discovery(path, head=True)
        else:
            self.send_response(404)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()

    def do_GET(self):
        path = self.path.split('?')[0]
        if path in ('/robots.txt', '/sitemap.xml'):
            self.send_discovery(path)
        elif path in ('/api/market-flows', '/api/stock-show/flows'):
            from tabs.stock_show.flows import snapshot
            try:
                self.send(200, snapshot())
            except (OSError, sqlite3.Error):
                self.send(503, {'error': 'Saved institutional flows are temporarily unavailable.'})
        elif path == '/api/stock-show/status':
            from tabs.stock_show.history import index_progress
            try:
                self.send(200, index_progress())
            except (OSError, ValueError):
                self.send(503, {'error': 'Index progress is unavailable.'})
        elif path in ('/api/stock-show', '/api/stock-show/backtest'):
            from tabs.stock_show import service
            try:
                params = parse_qs(urlsplit(self.path).query)
                handler = service.replay_request if path.endswith('/backtest') else service.scan_request
                result = handler(params)
                if result is None:
                    self.send(202, {'pending': True})
                elif result.get('pending'):
                    self.send(202, result)
                elif 'error' in result:
                    self.send(400, result)
                else:
                    self.send(200, result)
            except ValueError as error:
                self.send(400, {'error': str(error)})
            except (OSError, sqlite3.Error):
                self.send(503, {'error': 'Stock Show could not read or index the saved reports. Try again shortly.'})
            except RuntimeError as error:
                self.send(503, {'error': str(error)})
        elif path == '/api/history/status':
            from common.history_status import read_status
            self.send(200, read_status())
        elif path == '/api/deep-research/slots':
            from tabs.deep_research.research import display_settings
            from tabs.deep_research.slots import read_slots
            try:
                self.send(200, {'slots': read_slots(), 'settings': display_settings()})
            except (OSError, ValueError):
                self.send(503, {'error': 'Saved stock slots are temporarily unavailable.'})
        elif path == '/api/deep-research':
            from common.history_status import read_status
            from tabs.deep_research.research import summarize
            try:
                params = parse_qs(urlsplit(self.path).query)
                status = read_status()
                self.send(200, {**summarize(params.get('symbol', [])), 'historyStatus': status})
            except ValueError as error:
                self.send(400, {'error': str(error)})
            except sqlite3.Error:
                self.send(503, {'error': 'Saved stock history is temporarily unavailable.'})
        elif path == '/api/sector-news/sectors':
            from tabs.sector_news.rules import SECTORS
            installed = all(importlib.util.find_spec(module) for module in ('gnews', 'finnews', 'sklearn'))
            self.send(200, {'sectors': sorted(SECTORS), 'ready': installed,
                            'message': 'News engine ready.' if installed else
                            'News engine packages are missing. Install them with python -m pip install -r requirements.txt, then restart NEX.'})
        elif path == '/api/sector-news':
            from tabs.sector_news.engine import news
            try:
                if not all(importlib.util.find_spec(module) for module in ('gnews', 'finnews', 'sklearn')):
                    raise ImportError('Sector News dependencies are missing.')
                self.send(200, news(parse_qs(urlsplit(self.path).query, keep_blank_values=True)))
            except ValueError as error:
                self.send(400, {'error': str(error)})
            except BlockingIOError as error:
                self.send(503, {'error': str(error)})
            except ImportError:
                self.send(200, {'setupRequired': True,
                                'message': 'News engine packages are missing. Install them with python -m pip install -r requirements.txt, then restart NEX.'})
        elif path == '/api/chart':
            from tabs.chart.chart_data import aggregate, candles, price_ranges
            from tabs.chart.index_data import index_history, index_key
            from tabs.chart.studies import chart_studies
            params = parse_qs(urlsplit(self.path).query)
            try:
                symbol = params.get('symbol', [''])[0].strip().upper()
                timeframe = params.get('timeframe', ['day'])[0]
                if timeframe not in ('day', 'week', 'month'):
                    raise ValueError('Timeframe must be day, week, or month.')
                key = index_key(symbol)
                label, stale = symbol, False
                source = 'NSE daily Bhavcopy'
                if key:
                    label, daily, stale = index_history(key)
                    daily = aggregate(daily, 'day')
                    source = 'NSE historical index data'
                else:
                    daily = candles(symbol)
                rows = daily if timeframe == 'day' else aggregate(daily, timeframe)
                self.send(200, {'symbol': key or symbol, 'label': label, 'timeframe': timeframe,
                                'candles': rows, **chart_studies(rows, timeframe),
                                'ranges': price_ranges(daily),
                                'source': source, 'isIndex': bool(key), 'stale': stale, 'delayed': True})
            except ValueError as error:
                self.send(400, {'error': str(error)})
            except OSError as error:
                self.send(503, {'error': str(error)})
        elif path == '/api/opportunities/settings':
            from tabs.opportunities.opportunities import opportunity_settings
            self.send(200, opportunity_settings())
        elif path == '/api/opportunities':
            from common.history_status import analysis_start, read_status, scheduled_days
            from tabs.opportunities.opportunities import (
                DEFAULT_MARKET_CAP, SETTINGS, analysis_date, historical_start, screen, market_cap_threshold, session_count,
            )
            streaming = False
            connected = True
            stream_lock = threading.Lock()
            stream_done = threading.Event()
            heartbeat = None
            last_event = time.monotonic()

            def emit(event):
                nonlocal connected, last_event
                with stream_lock:
                    if streaming and connected and not stream_done.is_set():
                        try:
                            self.stream_event(event)
                            last_event = time.monotonic()
                        except OSError:
                            connected = False
                            stream_done.set()

            def keep_stream_alive():
                # Screening, reference lookups and SQLite cleanup can be quiet for a while.
                interval = max(0.1, min(10, SETTINGS['progress_timeout_seconds'] / 3))
                while not stream_done.wait(interval):
                    if time.monotonic() - last_event >= interval:
                        emit({'type': 'heartbeat'})

            def report(phase, message, completed=0, total=0):
                self.log_message('%s', message)
                emit({'type': 'progress', 'phase': phase, 'message': message,
                      'completed': completed, 'total': total})

            try:
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                cutoff = analysis_date(params.get('date', [SETTINGS['default_date'] or None])[0])
                period = params.get('period', ['sessions'])[0]
                if period == '5y':
                    start = historical_start(cutoff)
                    sessions = max(2, len(scheduled_days(start, cutoff)))
                elif period == 'sessions':
                    sessions = session_count(params['days'][0]) if 'days' in params else session_count()
                    start = analysis_start(cutoff, sessions)
                else:
                    raise ValueError('Choose a supported analysis period.')
                min_market_cap = market_cap_threshold(params.get('minMarketCap', [DEFAULT_MARKET_CAP])[0])
                if params.get('progress') == ['1']:
                    self.connection.settimeout(15)
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('X-Accel-Buffering', 'no')
                    self.send_header('Connection', 'close')
                    self.end_headers()
                    self.close_connection = True
                    streaming = True
                    emit({'type': 'progress', 'phase': 'checking', 'message': 'Checking saved files…'})
                    heartbeat = threading.Thread(target=keep_stream_alive, daemon=True)
                    heartbeat.start()
                status = read_status()
                report('coverage', 'Checking saved trading sessions for the selected period…')
                result = screen(cutoff=cutoff, sessions=sessions, min_market_cap=min_market_cap,
                                partial_since=start, on_progress=report, calendar_window=period == '5y')
                result['historyStatus'] = status
                result['minMarketCap'] = min_market_cap
                result['requestedDate'] = cutoff.isoformat()
                result['requestedFrom'] = start.isoformat()
                result['period'] = period
                if streaming:
                    emit({'type': 'result', 'data': result})
                else:
                    self.send(200, result)
            except ValueError as error:
                if streaming:
                    emit({'type': 'error', 'message': str(error)})
                else:
                    self.send(400, {'error': str(error)})
            except (sqlite3.Error, OSError) as error:
                self.log_error('Opportunities analysis failed (%s): %s', type(error).__name__, error)
                message = 'Could not access local market history. Check NEX’s data folder and available storage.'
                if streaming:
                    emit({'type': 'error', 'message': message})
                else:
                    self.send(500, {'error': message})
            finally:
                stream_done.set()
                if heartbeat is not None:
                    heartbeat.join()
        elif path in ('/api/research', '/api/research/deals', '/api/deep-research/valuation',
                      '/api/deep-research/valuation-history'):
            from tabs.stock_research.research import research, valid_symbol
            params = parse_qs(urlsplit(self.path).query)
            try:
                symbol = valid_symbol(params.get('symbol', [''])[0])
            except ValueError as error:
                return self.send(400, {'error': str(error)})
            try:
                if path.endswith('/deals'):
                    from tabs.stock_research.deals import historical_deals
                    return self.send(200, historical_deals(symbol))
                result = research(symbol, params.get('refresh') == ['1'])
                if path.endswith('/valuation'):
                    from tabs.deep_research.valuation import peer_valuation
                    result = peer_valuation(result)
                elif path.endswith('/valuation-history'):
                    from tabs.deep_research.valuation import chart_history
                    result = chart_history(result, params.get('peers') == ['1'])
                self.send(200, result)
            except ValueError as error:
                self.send(502, {'error': str(error)})
        elif path == '/api/ipos':
            from tabs.ipo_calendar.ipo import get_ipos
            self.send(200, {k: v for k, v in get_ipos().items() if not k.startswith('_')})
        elif path == '/api/ipos/offer':
            from tabs.ipo_calendar.ipo import offer_terms
            params = parse_qs(urlsplit(self.path).query)
            try:
                self.send(200, offer_terms(*(params.get(key, [''])[0] for key in ('symbol', 'start', 'end'))))
            except ValueError as error:
                self.send(400, {'error': str(error)})
        elif path == '/api/stocks/search':
            query = parse_qs(urlsplit(self.path).query).get('q', [''])[0]
            if not 2 <= len(query.strip()) <= 80:
                return self.send(400, {'error': 'Enter between 2 and 80 characters of a company name or symbol.'})
            try:
                self.send(200, market.search_stocks(query))
            except ValueError as error:
                self.send(502, {'error': str(error)})
        elif path == '/api/index-quotes':
            self.send(200, market.index_quotes())
        elif path == '/api/market-snapshots':
            from common.nse_updates import SNAPSHOT_SECONDS, in_snapshot_window
            from datetime import datetime
            from tabs.opportunities.opportunities import IST
            active = in_snapshot_window(datetime.now(IST))
            data = market.saved_market_snapshots(SNAPSHOT_SECONDS * 3 if active else float('inf'))
            self.send(200, {**data, 'refreshSeconds': SNAPSHOT_SECONDS})
        elif path == '/api/market-caps':
            report = market.market_caps()
            self.send(200, {'asOf': report['asOf'], 'values': report['values']})
        elif path == '/api/market-cap-history':
            from tabs.market_leaders.capitalization import PERIODS, compare
            period = parse_qs(urlsplit(self.path).query).get('period', ['1w'])[0]
            if period not in PERIODS:
                return self.send(400, {'error': 'Choose a supported comparison period.'})
            self.send(200, compare(period))
        elif path == '/api/gainers':
            try:
                self.send(200, market.gainers())
            except ValueError as error:
                self.send(502, {'error': str(error)})
        elif path == '/api/52-week-highs':
            try:
                self.send(200, market.highs())
            except ValueError as error:
                self.send(502, {'error': str(error)})
        elif path == '/':
            self.send_dashboard()
        elif path in ASSETS:
            name, mime = ASSETS[path]
            self.send(200, (ROOT / name).read_bytes(), mime)
        elif path == '/health':
            self.send(200, {'ok': True})
        else:
            self.send(404, {'error': 'Not found'})

    def do_POST(self):
        if self.path == '/api/deep-research/slots':
            return self.save_deep_research_slot()
        if self.path not in ('/api/import-highs', '/api/import-ipos'):
            return self.send(404, {'error': 'Not found'})
        try:
            origin = self.headers.get('Origin')
            host = self.headers.get('Host', '')
            if origin and origin not in (f'http://{host}', f'https://{host}'):
                return self.send(403, {'error': 'Cross-origin request rejected'})
            length = int(self.headers.get('Content-Length', 0))
            limit = 2_000_000
            if length <= 0 or length > limit:
                return self.send(413, {'error': f'Request exceeds the {limit // 1_000_000} MB limit.'})
            payload = json.loads(self.rfile.read(length))
            if self.path == '/api/import-ipos':
                from tabs.ipo_calendar.ipo import import_csv
                self.send(200, import_csv(payload.get('csv', '')))
            else:
                self.send(200, market.import_highs(payload.get('csv', ''), payload.get('date', '')))
        except (ValueError, TypeError, csv.Error, AttributeError) as error:
            self.send(400, {'error': str(error)})
        except (sqlite3.Error, OSError):
            self.send(500, {'error': 'Could not save the import. Check that the NEX data folder is writable and has free space.'})

    def save_deep_research_slot(self):
        from tabs.deep_research.slots import update_slot
        # Require JSON so a cross-origin HTML form cannot change the slots.
        if self.headers.get_content_type() != 'application/json':
            return self.send(415, {'error': 'Expected JSON.'})
        try:
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= 4096:
                return self.send(413, {'error': 'Invalid request size.'})
            payload = json.loads(self.rfile.read(length))
            updated, slots = update_slot(payload['index'], payload['expected'], payload['stock'])
        except (ValueError, TypeError, KeyError):
            return self.send(400, {'error': 'Could not read the requested slot update.'})
        except OSError:
            return self.send(503, {'error': 'Could not save stock slots. Try again.'})
        self.send(200 if updated else 409, {'slots': slots})


class LocalServer(ThreadingHTTPServer):
    # Avoid two Windows processes silently serving different app versions on one port.
    allow_reuse_address = False
    allow_reuse_port = False

    def handle_error(self, request, client_address):
        error = sys.exception()
        if isinstance(error, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            print(f'Client disconnected: {client_address[0]}', file=sys.stderr, flush=True)
            return
        super().handle_error(request, client_address)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--host', default='127.0.0.1', help='Bind address (default: 127.0.0.1)')
    args = parser.parse_args()
    dashboard_response()
    from tabs.opportunities.opportunities import prune_csv_cache
    prune_csv_cache()
    try:
        server = LocalServer((args.host, args.port), Handler)
    except OSError as error:
        if error.errno in (48, 98, 10048):
            parser.exit(1, f'Port {args.port} is already in use. Stop the earlier NEX server or run with --port another-number.\n')
        raise
    display_host = '127.0.0.1' if args.host in ('0.0.0.0', '') else args.host
    print(f'NEX is running at http://{display_host}:{args.port} (Ctrl+C to stop)', flush=True)
    if args.host in ('0.0.0.0', ''):
        print(f'Other devices can connect using this device’s local IP address on port {args.port}.', flush=True)
    from common import history_status
    from common import nse_updates
    from tabs.stock_show import flows
    history_stop = threading.Event()
    try:
        prune_json_cache()
        history_status.initialize()
        threading.Thread(target=history_status.run, args=(history_stop,), daemon=True,
                         name='nse-history-worker').start()
        threading.Thread(target=flows.run, args=(history_stop,), daemon=True,
                         name='nse-institutional-flows').start()
        threading.Thread(target=nse_updates.run_snapshots, args=(history_stop,), daemon=True,
                         name='nse-market-snapshots').start()
        threading.Thread(target=nse_updates.run_reports, args=(history_stop,), daemon=True,
                         name='nse-market-reports').start()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        history_stop.set()
        server.server_close()

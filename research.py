"""Public Screener company research with explicit provenance and a transparent score."""
import json
import math
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from urllib.error import HTTPError
from urllib.parse import quote, urljoin
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / '.runtime/packages'))
try:
    from bs4 import BeautifulSoup
except ImportError as error:
    raise RuntimeError('Run python scripts/setup_research.py to install the research parser.') from error

DATA = ROOT / 'data/research'
BASE = 'https://www.screener.in'
LOCK = threading.Lock()
SECTOR_INDICES = {'Nifty FMCG', 'Nifty IT', 'Nifty Bank', 'Nifty Auto', 'Nifty Pharma',
                  'Nifty Metal', 'Nifty Realty', 'Nifty Energy', 'Nifty Financial Services',
                  'Nifty Healthcare', 'Nifty Oil & Gas', 'Nifty PSU Bank', 'Nifty Media'}


def text(node):
    return ' '.join(node.get_text(' ', strip=True).split()) if node else ''


def numeric(value):
    try:
        result = float(str(value).replace(',', '').replace('%', '').strip())
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def valid_symbol(symbol):
    symbol = str(symbol).strip().upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9&.\-]{0,29}', symbol):
        raise ValueError('Choose an NSE stock symbol, for example VBL or TCS.')
    return symbol


def source_link(href):
    url = urljoin(BASE, href or '')
    return url if url.startswith('https://') else None


def fetch_html(url):
    with urlopen(Request(url, headers={'User-Agent': 'NEX-Personal-Research/1.0'}), timeout=18) as response:
        if '/login' in response.url or '/register' in response.url:
            raise ValueError('Screener requires sign-in for this page.')
        return response.read(5_000_000).decode('utf-8')


def table_rows(section):
    table = section.select_one('table.data-table') if section else None
    if not table:
        return [], []
    headers = [text(cell) for cell in table.select('thead th')]
    if not headers:
        first = table.find('tr')
        headers = [text(cell) for cell in first.find_all(['th', 'td'])]
    rows = []
    for tr in table.select('tr'):
        cells = tr.find_all('td', recursive=False)
        if cells:
            rows.append((tr, [text(cell) for cell in cells]))
    return headers, rows


def parse_page(html, source, symbol):
    soup = BeautifulSoup(html, 'html.parser')
    top = soup.select_one('#top')
    if not top or not soup.select_one('#top-ratios'):
        raise ValueError('Screener did not return a public company research page.')
    metrics = {}
    for li in soup.select('#top-ratios li'):
        name = text(li.select_one('.name'))
        numbers = [numeric(text(n)) for n in li.select('.number')]
        metrics[name] = dict(value=numbers[0] if numbers else None, display=text(li.select_one('.value')))
    def metric(name):
        return metrics.get(name, {}).get('value')
    change = numeric(text(top.select_one('.font-size-12.up, .font-size-12.down')))
    as_of = text(top.select_one('.font-size-11')) or None
    ranges = {}
    for table in soup.select('.ranges-table'):
        heading = text(table.find('th'))
        ranges[heading] = {text(cells[0]).rstrip(':'): numeric(text(cells[1]))
                           for tr in table.select('tr') if len(cells := tr.find_all('td')) == 2}
    peers_section = soup.select_one('#peers')
    headers, raw_peers = table_rows(peers_section)
    peers = []
    target = None
    company_id = (soup.select_one('#company-info') or {}).get('data-company-id')
    for tr, cells in raw_peers:
        if tr.find_parent('tfoot') or len(cells) < 2:
            continue
        values = {}
        for heading, value in zip(headers[1:], cells[1:]):
            label = heading.casefold()
            key = next((key for needle, key in [('market capitalization','marketCap'), ('mar cap','marketCap'),
                        ('quarterly profit','profitGrowth'), ('qtr profit var','profitGrowth'),
                        ('quarterly sales','salesGrowth'), ('qtr sales var','salesGrowth'),
                        ('return on capital','roce'), ('roce','roce'), ('price to earning','pe'), ('p/e','pe'),
                        ('current price','price'), ('cmp','price')] if needle in label), None)
            if key:
                values[key] = numeric(value)
        link = tr.select_one('td a')
        row = dict(name=cells[0], url=source_link(link.get('href')) if link else source,
                   isTarget=bool(company_id and tr.get('data-row-company-id') == company_id), **values)
        if row['isTarget']:
            target = row
        peers.append(row)
    industry_links = [dict(name=text(a), url=source_link(a.get('href'))) for a in soup.select('#peers a[title="Broad Industry"], #peers a[title="Industry"]')]
    benchmark = next((dict(name=text(a), url=source_link(a.get('href'))) for a in soup.select('#peers .dropdown-content a') if text(a) in SECTOR_INDICES), None)
    peer_note = next((text(p) for p in peers_section.select('p') if 'No strong listed competitors' in text(p)), '') if peers_section else ''
    headers_bs, balance_rows = table_rows(soup.select_one('#balance-sheet'))
    balance = {cells[0].replace('+', '').strip(): [numeric(x) for x in cells[1:]] for _, cells in balance_rows}
    def last(label):
        values = balance.get(label, [])
        return values[-1] if values else None
    borrowings, equity, reserves = last('Borrowings'), last('Equity Capital'), last('Reserves')
    debt_equity = borrowings / (equity + reserves) if None not in (borrowings, equity, reserves) and equity + reserves > 0 else None
    calls = []
    for li in soup.select('.concalls li')[:8]:
        date = text(li.find('div'))
        if not date:
            continue
        call = dict(period=date, transcript=None, presentation=None, summary=None, recording=None)
        for a in li.select('a[href]'):
            label = text(a).casefold()
            key = {'transcript': 'transcript', 'ppt': 'presentation', 'rec': 'recording'}.get(label)
            if key:
                call[key] = source_link(a.get('href'))
        button = li.select_one('button[data-url]')
        if button and 'AI Summary' in text(button):
            call['summary'] = source_link(button.get('data-url'))
        if call['transcript'] or call['summary']:
            calls.append(call)
    comparison = []
    for key, label in [('roce', 'ROCE'), ('salesGrowth', 'Quarterly sales growth YoY'), ('profitGrowth', 'Quarterly profit growth YoY')]:
        eligible = [p[key] for p in peers if p.get(key) is not None]
        value = target.get(key) if target else None
        comparison.append(dict(metric=label, value=value, peerMedian=median(eligible) if eligible else None,
                               rank=1 + sum(v > value for v in eligible) if value is not None else None,
                               count=len(eligible)))
    score = analytics_score(metric('ROCE'), metric('ROE'), ranges.get('Compounded Sales Growth', {}).get('3 Years'),
                            ranges.get('Compounded Profit Growth', {}).get('3 Years'), debt_equity,
                            ' '.join(i['name'] for i in industry_links))
    return dict(symbol=symbol, name=text(top.find('h1')), source=source, asOf=as_of, dayChange=change,
                marketCap=metric('Market Cap'), metrics=metrics, ranges=ranges, peers=peers,
                peerNote=peer_note, industries=industry_links, benchmark=benchmark,
                peerComparison=comparison, score=score, calls=calls,
                financialBasis='Consolidated' if '/consolidated/' in source else 'Standalone',
                balancePeriod=headers_bs[-1] if headers_bs else None)


def analytics_score(roce, roe, sales_growth, profit_growth, debt_equity, industry=''):
    signals = [('ROCE', roce, 25, 30), ('ROE', roe, 20, 25),
               ('3-year sales CAGR', sales_growth, 20, 20), ('3-year profit CAGR', profit_growth, 20, 20),
               ('Debt / equity', debt_equity, 15, 2)]
    components = []
    for label, value, weight, target in signals:
        points = None if value is None else max(0, min(1, 1-value/target if label == 'Debt / equity' else value/target)) * weight
        components.append(dict(label=label, value=value, weight=weight, points=round(points, 2) if points is not None else None,
                               formula=f'clamp(1 - debt/equity / {target}, 0, 1) × {weight}' if label == 'Debt / equity' else f'clamp(value / {target}, 0, 1) × {weight}'))
    coverage = sum(c['weight'] for c in components if c['points'] is not None)
    financial = bool(re.search(r'bank|insurance|financial|finance|lending', industry, re.I))
    value = round(sum(c['points'] or 0 for c in components) / coverage * 100) if coverage >= 60 and not financial else None
    return dict(value=value, coverage=coverage, components=components,
                note='NEX financial-quality heuristic, not a Screener rating or return forecast. Missing inputs are excluded and weights are rescaled.' if not financial else 'This model is not suitable for financial-sector companies; no aggregate score is shown.')


def research(symbol, refresh=False):
    symbol = valid_symbol(symbol)
    path = DATA / f'{symbol}.json'
    with LOCK:
        cached = None
        try:
            cached = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
        if cached and time.time() - path.stat().st_mtime < (60 if refresh else 600):
            return dict(cached, cached=True)
        source = f'{BASE}/company/{quote(symbol, safe="")}/consolidated/'
        try:
            try:
                html = fetch_html(source)
            except HTTPError as error:
                if error.code != 404:
                    raise
                source = f'{BASE}/company/{quote(symbol, safe="")}/'
                html = fetch_html(source)
            result = parse_page(html, source, symbol)
            if not result['marketCap'] and not result['peers'] and not result['calls']:
                raise ValueError('No company research fields found on the Screener page.')
            result['warnings'] = []
            result['sectorPerformance'] = None
            if result['benchmark']:
                try:
                    benchmark = parse_page(fetch_html(result['benchmark']['url']), result['benchmark']['url'], 'INDEX')
                    same_date = bool(result['asOf'] and result['asOf'] == benchmark['asOf'])
                    stock_year = result['ranges'].get('Stock Price CAGR', {}).get('1 Year')
                    index_year = benchmark['metrics'].get('CAGR 1Yr', {}).get('value')
                    result['sectorPerformance'] = dict(name=benchmark['name'], source=benchmark['source'], asOf=benchmark['asOf'],
                        sameDate=same_date, dayChange=benchmark['dayChange'], yearChange=index_year, stockYearChange=stock_year,
                        dayExcess=result['dayChange']-benchmark['dayChange'] if same_date and None not in (result['dayChange'], benchmark['dayChange']) else None,
                        yearExcess=stock_year-index_year if same_date and None not in (stock_year,index_year) else None)
                except (OSError, ValueError):
                    result['warnings'].append('Sector benchmark page unavailable; comparison is not calculated.')
            result.update(fetchedAt=datetime.now(timezone.utc).isoformat(), cached=False)
            DATA.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(result, allow_nan=False), encoding='utf-8')
            temporary.replace(path)
            return result
        except (OSError, ValueError) as error:
            if cached:
                return dict(cached, cached=True, warnings=[f'Screener refresh failed ({type(error).__name__}). Showing saved research from {cached["fetchedAt"]}.'])
            raise ValueError('Screener research is unavailable for this symbol. Check its Screener page or retry later.') from error


def latest_deals(symbol):
    symbol = valid_symbol(symbol)
    path = ROOT / 'data/nse-deals.json'
    warning = None
    with LOCK:
        payload = None
        try:
            saved = json.loads(path.read_text(encoding='utf-8'))
            if time.time() - path.stat().st_mtime < 300:
                payload = saved
        except (OSError, ValueError):
            saved = None
        if payload is None:
            try:
                with urlopen(Request('https://www.nseindia.com/api/snapshot-capital-market-largedeal', headers={'Accept':'application/json', 'User-Agent':'NSE-Research-Local/1.0'}), timeout=15) as response:
                    payload = json.load(response)
                if not isinstance(payload, dict) or not isinstance(payload.get('BULK_DEALS_DATA'), list):
                    raise ValueError('Unexpected NSE deals format')
                path.parent.mkdir(exist_ok=True)
                path.write_text(json.dumps(payload), encoding='utf-8')
            except (OSError, ValueError):
                payload = saved
                warning = 'NSE deals feed unavailable.' + (' Showing saved session from the last successful retrieval.' if saved else '')
    rows = []
    for kind, key in [('Bulk', 'BULK_DEALS_DATA'), ('Block', 'BLOCK_DEALS_DATA')]:
        for row in (payload or {}).get(key, []):
            if str(row.get('symbol','')).upper() == symbol:
                rows.append(dict(kind=kind, date=row.get('date'), participant=row.get('clientName'), side=row.get('buySell'), quantity=numeric(row.get('qty')), price=numeric(row.get('watp'))))
    return dict(rows=rows, asOf=(payload or {}).get('as_on_date'), available=payload is not None, warning=warning,
                source='https://www.nseindia.in/report-detail/display-bulk-and-block-deals',
                note='Supplementary NSE source: latest disclosed session only, not a historical search. No matching rows does not rule out deals on other dates.')

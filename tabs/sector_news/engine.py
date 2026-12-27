"""Normalize, classify, cluster, and summarize sector news without AI."""
import re
import sqlite3
import threading
import time
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from common.json_cache import read_json_cache
from common.paths import DATA
from tabs.opportunities.opportunities import IST
from tabs.opportunities.reference_data import cached_reference, fetch_sectors
from tabs.sector_news import feeds, market_data, rules

CACHE = OrderedDict()
REQUEST_LOCK = threading.Lock()
LABELS = ('Positive', 'Negative', 'Neutral', 'Mixed')


def canonical_url(url):
    parts = urlsplit(url)
    query = [(key,value) for key,value in parse_qsl(parts.query) if not key.lower().startswith('utm_')]
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip('/'), urlencode(sorted(query)), ''))


def cluster(articles):
    if not articles:
        return []
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    try:
        matrix = TfidfVectorizer(ngram_range=(1,2), stop_words='english').fit_transform(
            [article['title'] for article in articles])
        similarity = cosine_similarity(matrix)
    except ValueError:
        similarity = None
    groups = []
    for index, article in enumerate(articles):
        published = datetime.fromisoformat(article['publishedAt'])
        if similarity is not None:
            for first, group in groups:
                reference = articles[first]
                if abs(published - datetime.fromisoformat(reference['publishedAt'])) > timedelta(days=3):
                    continue
                if article['companies'] and reference['companies'] and not set(article['companies']).intersection(reference['companies']):
                    continue
                if article['eventDate'] and reference['eventDate'] and article['eventDate'] != reference['eventDate']:
                    continue
                if similarity[index, first] >= .68:
                    group.append(article)
                    break
            else:
                groups.append((index, [article]))
        else:
            groups.append((index, [article]))
    events = []
    for _, group in groups:
        primary = group[0]
        sentiments = {row['sentiment'] for row in group} - {'Neutral'}
        label = 'Mixed' if len(sentiments) > 1 else next(iter(sentiments), 'Neutral')
        event_dates = {row['eventDate'] for row in group if row['eventDate']}
        events.append({
            'title': primary['title'], 'publishedAt': primary['publishedAt'], 'sentiment': label,
            'eventDate': next(iter(event_dates)) if len(event_dates) == 1 else None,
            'companies': sorted({item for row in group for item in row['companies']}),
            'sectors': sorted({item for row in group for item in row['sectors']}),
            'categories': sorted({item for row in group for item in row['categories']} - {'Unclassified'}) or ['Unclassified'],
            'topics': sorted({item for row in group for item in row['topics']}),
            'sources': [{key: row[key] for key in ('title', 'url', 'publisher', 'publishedAt', 'provider', 'redirect')}
                        for row in group],
        })
    return sorted(events, key=lambda event: event['publishedAt'], reverse=True)


def summarize(articles, events, aliases):
    def tally(field):
        counts = Counter(item for event in events for item in event[field])
        return [{'name': name, 'count': count} for name,count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]

    sentiment = Counter(row['sentiment'] for row in articles)
    categories, topics, companies = (tally(field) for field in ('categories','topics','companies'))
    for item in companies:
        item['symbol'] = item['name']
        item['name'] = aliases.get(item['symbol'], item['symbol'])
    period = f'{len(articles)} articles grouped into {len(events)} distinct events.'
    top_category = next((item for item in categories if item['name'] != 'Unclassified'), None)
    if top_category:
        period += f' Most reported category: {top_category["name"]} ({top_category["count"]} events).'
    return {'articles': len(articles), 'events': len(events), 'period': period,
            'sentiment': {label: sentiment[label] for label in LABELS},
            'categories': categories, 'companies': companies[:10], 'topics': topics[:10]}


def query_parameters(params):
    today = datetime.now(IST).date()
    try:
        start = date.fromisoformat(params.get('start', [(today-timedelta(days=6)).isoformat()])[0])
        end = date.fromisoformat(params.get('end', [today.isoformat()])[0])
    except ValueError:
        raise ValueError('Use valid start and end dates.') from None
    sector = params.get('sector', [''])[0]
    symbol = params.get('symbol', [''])[0].strip().upper()
    region = params.get('region', ['india'])[0]
    if end < start or end > today or (end-start).days > 90:
        raise ValueError('Choose a date range of up to 91 days ending no later than today.')
    if sector and sector not in rules.SECTORS:
        raise ValueError('Choose a known sector.')
    if symbol and not re.fullmatch(r'[A-Z0-9][A-Z0-9&.\-]{0,29}', symbol):
        raise ValueError('Enter a valid NSE symbol.')
    if region not in ('india', 'global'):
        raise ValueError('Choose India or Global.')
    return start, end, sector, symbol, region


def sources(query, start, end, region):
    available, warnings, raw = [], [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = {'gnews': pool.submit(feeds.google_news, query, start, end, region),
                 'fin-news': pool.submit(feeds.financial_news)}
        for provider, task in tasks.items():
            try:
                rows = task.result()
                available.append({'provider': provider, 'fetched': len(rows)})
                raw.extend((row, provider) for row in rows)
            except Exception as error:
                available.append({'provider': provider, 'fetched': None})
                warnings.append(f'{provider} was unavailable ({type(error).__name__}).')
    return available, warnings, raw


def news(params):
    key = query_parameters(params)
    if not REQUEST_LOCK.acquire(blocking=False):
        raise BlockingIOError('A news refresh is already running. Try again in a moment.')
    try:
        if key in CACHE and time.monotonic() - CACHE[key][0] < 300:
            CACHE.move_to_end(key)
            return CACHE[key][1]
        start, end, sector, symbol, region = key
        try:
            directory, _ = read_json_cache(DATA / 'companies.json')
        except (OSError, ValueError):
            directory = {}
        aliases = rules.entity_index(directory.get('rows', []))
        if symbol:
            aliases.setdefault(symbol, symbol)
        industries, sector_warning = cached_reference('sectors', 'nifty-total-market', fetch_sectors)
        subject = aliases.get(symbol, symbol) or sector or 'financial markets'
        query = f'"{subject}"' if sector or symbol else subject
        if sector and not symbol and sector in rules.SECTORS:
            query = ' OR '.join([query, *(f'"{word}"' for word in rules.SECTORS[sector][:3])])
        if region == 'india':
            query = f'({query}) India'
        coverage, warnings, raw = sources(query, start, end, region)
        if sector_warning:
            warnings.append(sector_warning)
        articles = []
        urls = set()
        undated = 0
        for raw_article, provider in raw:
            article = feeds.normalize(raw_article, provider)
            if not article:
                continue
            if not article['publishedAt']:
                undated += 1
                continue
            day = datetime.fromisoformat(article['publishedAt']).astimezone(IST).date()
            url = canonical_url(article['url'])
            if not start <= day <= end or url in urls:
                continue
            classified = rules.classify(article, aliases, industries)
            if symbol and symbol not in classified['companies']:
                continue
            if sector and sector not in classified['sectors']:
                continue
            if region == 'india' and provider == 'fin-news' and not classified['companies'] and not re.search(r'\b(?:India|Indian|NSE|Nifty|Sensex|RBI)\b', article['title']+' '+article['description'], re.I):
                continue
            urls.add(url)
            articles.append(classified)
        articles.sort(key=lambda article: (article['publishedAt'], article['url']))
        events = cluster(articles)
        if undated:
            warnings.append(f'{undated} undated feed item(s) were omitted from the period.')
        if not articles and any(feed['fetched'] is not None for feed in coverage):
            warnings.append('No matching dated articles were returned for these filters.')
        try:
            market = market_data.compare(events, start, end, sector, industries, symbol)
        except (OSError, sqlite3.Error):
            market = {'observations': [], 'correlations': [], 'note': 'Local market history is unavailable.'}
        result = {'summary': summarize(articles, events, aliases), 'timeline': events,
                  'market': market, 'feeds': coverage, 'warnings': warnings,
                  'updatedAt': datetime.now(timezone.utc).isoformat()}
        CACHE[key] = (time.monotonic(), result)
        CACHE.move_to_end(key)
        while len(CACHE) > 12:
            CACHE.popitem(last=False)
        return result
    finally:
        REQUEST_LOCK.release()

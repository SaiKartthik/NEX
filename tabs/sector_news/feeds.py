"""Free-feed adapters and common article fields."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(value, limit):
    parser = TextOnly()
    parser.feed(str(value or '')[:6000])
    return ' '.join(' '.join(parser.parts).split())[:limit]


def published_time(value):
    for parse in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            timestamp = parse(value)
            if timestamp.tzinfo is not None:
                return timestamp.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError, OverflowError):
            continue
    return None


def normalize(row, provider):
    title = plain(row.get('title'), 350)
    url = row.get('url') or row.get('link') or ''
    if not isinstance(url, str) or len(url) > 4000:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if not title or parts.scheme not in ('http', 'https') or not host or parts.username is not None:
        return None
    publisher = row.get('publisher') or row.get('source')
    if isinstance(publisher, dict):
        publisher = publisher.get('title')
    return {
        'title': title, 'url': url, 'publisher': plain(publisher, 120) or ('CNBC' if provider == 'fin-news' else host),
        'publishedAt': published_time(row.get('published date') or row.get('pubDate')),
        'description': plain(row.get('description'), 500), 'provider': provider,
        'redirect': host == 'news.google.com',
    }


def google_news(query, start, end, region):
    import feedparser
    from gnews import GNews

    class BoundedGoogleNews(GNews):
        def _fetch_feed(self, url):
            with urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=6) as response:
                body = response.read(2_000_001)
                status = response.status
            if len(body) > 2_000_000:
                raise ValueError('RSS feed exceeds the download limit.')
            feed = feedparser.parse(body)
            if feed.bozo and not feed.entries:
                raise ValueError('Google News returned an invalid RSS feed.')
            feed['status'] = status
            return feed

        def _process(self, item):
            # Retain the feed link and publisher without fetching article or redirect pages.
            publisher = item.get('source', {})
            title = item.get('title', '')
            if publisher.get('title'):
                title = title.removesuffix(' - ' + publisher['title'])
            return {'title': title, 'url': item.get('link'), 'publisher': publisher,
                    'published date': item.get('published'), 'description': title}

    first = start - timedelta(days=1)
    client = BoundedGoogleNews(language='en', country='IN' if region == 'india' else 'US',
                   start_date=(first.year, first.month, first.day),
                   end_date=tuple((end + timedelta(days=1)).timetuple()[:3]),
                   max_results=40, max_retries=0)
    return client.get_news(quote(query))


def financial_news():
    from finnews.client import News
    from finnews.parser import NewsParser

    class BoundedParser(NewsParser):
        def _make_request(self, url, params=None):
            with urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=6) as response:
                body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise ValueError('RSS feed exceeds the download limit.')
            return self._parse_response(body)

    cnbc = News().cnbc
    cnbc.news_parser = BoundedParser(client='cnbc')
    return cnbc.news_feed(topic='top_news')[:60]

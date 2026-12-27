import importlib.util
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from tabs.sector_news import engine, feeds, market_data, rules


class SectorNewsTests(unittest.TestCase):
    def test_manually_labelled_headlines(self):
        cases = [
            ('Sun Pharma receives USFDA approval on 15 December 2026', 'Healthcare', 'SUNPHARMA', 'Regulatory approval', 'Positive'),
            ('HAL wins order from Ministry of Defence', 'Defence', 'HAL', 'Order win', 'Positive'),
            ('HDFC Bank net profit falls as earnings miss estimates', 'Financial Services', 'HDFCBANK', 'Corporate results', 'Negative'),
            ('TCS appoints new CEO for its IT services business', 'Information Technology', 'TCS', 'Leadership change', 'Neutral'),
            ('Automaker Maruti Suzuki launches electric vehicle but recalls older models', 'Automobile and Auto Components', 'MARUTI', 'Product launch', 'Negative'),
        ]
        for title, sector, symbol, category, sentiment in cases:
            with self.subTest(symbol=symbol):
                result = rules.classify({'title': title}, rules.entity_index([]), {symbol: sector})
                self.assertIn(sector, result['sectors'])
                self.assertIn(symbol, result['companies'])
                self.assertIn(category, result['categories'])
                self.assertEqual(result['sentiment'], sentiment)

    def test_sentiment_negation_speculation_and_mixed_signals(self):
        self.assertEqual(rules.sentiment('Company denies layoffs and awaits approval'), 'Neutral')
        self.assertEqual(rules.sentiment('Profit rises but regulator issues warning'), 'Mixed')

    def test_article_date_and_event_date_are_separate(self):
        item = feeds.normalize({'title': 'TCS appoints CEO on 10 December 2026',
                                'published date': 'Fri, 11 Dec 2026 20:00:00 GMT',
                                'url': 'https://news.google.com/rss/articles/example',
                                'publisher': {'title': 'Example News'}}, 'gnews')
        result = rules.classify(item, rules.entity_index([]), {})
        self.assertEqual(result['publishedAt'], '2026-12-11T20:00:00+00:00')
        self.assertEqual(result['eventDate'], '2026-12-10')
        self.assertTrue(result['redirect'])
        self.assertIsNone(feeds.published_time('2026-12-11'))
        self.assertIsNone(feeds.normalize({'title': 'Unsafe URL', 'url': 'javascript:alert(0)'}, 'gnews'))

    @unittest.skipUnless(importlib.util.find_spec('sklearn'), 'Install the news dependencies to validate clustering.')
    def test_syndication_and_source_links(self):
        fixture = {'title': 'HAL wins large defence order for helicopters', 'sentiment': 'Positive',
                   'publishedAt': '2026-12-11T10:00:00+00:00', 'eventDate': None,
                   'companies': ['HAL'], 'sectors': ['Defence'], 'topics': ['defence'],
                   'categories': ['Order win'], 'provider': 'gnews', 'redirect': False}
        articles = [dict(fixture, publisher=publisher, url=url) for publisher, url in
                    [('Wire', 'https://example.com/1'), ('Syndicator', 'https://example.org/2')]]
        articles.append(dict(articles[0], title='HAL CEO resigns amid leadership reshuffle', url='https://example.com/3',
                             categories=['Leadership change'], sentiment='Neutral'))
        events = engine.cluster(articles)
        self.assertEqual(len(events), 2)
        self.assertEqual([source['url'] for source in events[0]['sources']], [item['url'] for item in articles[:2]])
        summary = engine.summarize(articles, events, {'HAL': 'Hindustan Aeronautics'})
        self.assertEqual(summary['sentiment'], {'Positive': 2, 'Negative': 0, 'Neutral': 1, 'Mixed': 0})
        self.assertEqual(summary['companies'][0]['count'], 2)

    def test_one_provider_failure_is_reported(self):
        with patch.object(feeds, 'google_news', side_effect=TimeoutError), patch.object(feeds, 'financial_news', return_value=[{'title': 'Example'}]):
            coverage, warnings, rows = engine.sources('India', date(2026, 12, 10), date(2026, 12, 11), 'india')
        self.assertIsNone(coverage[0]['fetched'])
        self.assertEqual(coverage[1]['fetched'], 1)
        self.assertIn('unavailable', warnings[0])
        self.assertEqual(rows[0][1], 'fin-news')

    def test_market_join_uses_next_session_after_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'history.db'
            connection = sqlite3.connect(db)
            with connection:
                connection.execute('CREATE TABLE prices(date, symbol, series, close, volume)')
                connection.executemany('INSERT INTO prices VALUES (?, ?, ?, ?, ?)', [
                    ('2026-12-10', 'TCS', 'EQ', 90, 100),
                    ('2026-12-11', 'TCS', 'EQ', 100, 200),
                    ('2026-12-14', 'TCS', 'EQ', 110, 300),
                    ('2026-12-11', 'INFY', 'EQ', 100, 300),
                    ('2026-12-14', 'INFY', 'EQ', 96, 300),
                ])
            connection.close()
            event = {'publishedAt': '2026-12-11T10:01:00+00:00', 'companies': ['TCS'], 'sentiment': 'Positive'}
            sector = 'Information Technology'
            with patch.object(market_data.opportunities, 'DB', db):
                result = market_data.compare([event], date(2026, 12, 11), date(2026, 12, 11),
                                             sector, {'TCS': sector, 'INFY': sector})
        self.assertEqual(result['correlations'], [])
        self.assertEqual(result['observations'], [
            {'date': '2026-12-14', 'previousDate': '2026-12-11', 'events': 1, 'constituents': 2, 'sentimentBalance': 1,
             'return': 3, 'breadth': 50, 'volumeChange': 20,
             'stocks': [{'symbol': 'TCS', 'return': 10, 'volume': 300}]},
        ])

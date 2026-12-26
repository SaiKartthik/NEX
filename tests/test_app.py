import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tabs.market_leaders import market as app


class DataTests(unittest.TestCase):
    def test_ranking_uses_prices_not_misleading_feed_field(self):
        payload = {'allSec': {'timestamp': '24-Dec-2026 16:00:00', 'data': [
            {'symbol': 'LOW', 'ltp': 101, 'prev_price': 100, 'net_price': 999},
            {'symbol': 'HIGH', 'ltp': 120, 'prev_price': 100},
            {'symbol': 'BAD', 'ltp': 50, 'prev_price': 0},
            {'symbol': 'DOWN', 'ltp': 90, 'prev_price': 100}]}}
        rows = app.normalize(payload)['groups']['allSec']['rows']
        self.assertEqual([row['symbol'] for row in rows], ['HIGH', 'LOW'])
        self.assertAlmostEqual(rows[0]['gain'], 20)

    def test_unexpected_response_rejected(self):
        for payload in ({}, [], {'allSec': {'data': 'bad'}}):
            with self.assertRaises(ValueError):
                app.normalize(payload)

    def test_csv_quoted_prices_and_absent_optional_fields(self):
        result = app.import_highs('\ufeffSymbol,Series,LTP,%chng,New 52W/H Price\nABC,EQ,"1,200.50",2.5,1250\nXYZ,EQ,400,-1,410', '2026-12-24')
        self.assertEqual(result['rows'][0]['price'], 1200.5)
        self.assertEqual(result['rows'][0]['high'], 1250)
        self.assertEqual(result['rows'][1]['gain'], -1)
        self.assertEqual(result['rows'][0]['volume'], '—')

    def test_csv_date_and_columns_required(self):
        with self.assertRaises(ValueError):
            app.import_highs('Symbol,LTP\nABC,10', '')
        with self.assertRaises(ValueError):
            app.import_highs('Wrong,Columns\na,b', '2026-12-24')

    def test_feed_failure_preserves_cache_and_warns(self):
        with patch.object(app, 'LAST_ATTEMPT', 0), patch.object(app, 'read_cache', return_value={'groups': {}, 'fetchedAt': 'old'}), patch.object(app, 'urlopen', side_effect=URLError('offline')):
            result = app.gainers()
            self.assertTrue(result['cached'])
            self.assertIn('last saved', result['warning'])
            self.assertEqual(result['fetchedAt'], 'old')

    def test_feed_failure_without_cache_is_error(self):
        with patch.object(app, 'LAST_ATTEMPT', 0), patch.object(app, 'read_cache', return_value=None), patch.object(app, 'urlopen', side_effect=URLError('offline')):
            with self.assertRaises(ValueError):
                app.gainers()

    def test_nonfinite_number_rejected(self):
        self.assertIsNone(app.number('NaN'))
        self.assertIsNone(app.number('Infinity'))

    def test_equity_directory_headers_and_search(self):
        rows = app.parse_directory('SYMBOL,NAME OF COMPANY, SERIES, ISIN NUMBER\nTCS,Tata Consultancy Services Limited,EQ,INE467B01029\nTATASTEEL,Tata Steel Limited,EQ,INE081A01020')
        self.assertEqual(rows[0]['series'], 'EQ')
        directory = {'rows': rows, 'fetchedAt': '2026-12-26'}
        import json
        with patch.object(Path, 'read_text', return_value=json.dumps(directory)), patch.object(Path, 'stat') as stat, patch.object(app, 'read_cache', return_value=None):
            stat.return_value.st_mtime = app.time.time()
            result = app.search_stocks('tata consultancy')
            self.assertEqual(result['total'], 1)
            self.assertEqual(result['results'][0]['symbol'], 'TCS')
            self.assertIsNone(result['results'][0]['quote'])
            self.assertEqual(app.search_stocks('unknown')['total'], 0)
            self.assertEqual(app.search_stocks('tata')['total'], 2)

    def test_search_validation(self):
        for query in ('', 'a', 'x' * 81):
            with self.assertRaises(ValueError):
                app.search_stocks(query)


if __name__ == '__main__':
    unittest.main()

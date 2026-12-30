"""Market Overview must compare dated reports without inventing missing values."""
import unittest
from datetime import date
from unittest.mock import patch
from urllib.error import HTTPError

from tabs.market_leaders import capitalization as caps


class MarketCapTests(unittest.TestCase):
    def setUp(self):
        caps.historical_report.cache_clear()
        self.addCleanup(caps.historical_report.cache_clear)

    def test_calendar_periods(self):
        self.assertEqual(caps.target_date(date(2024, 3, 31), '1m'), date(2024, 2, 29))
        self.assertEqual(caps.target_date(date(2024, 2, 29), '12m'), date(2023, 2, 28))
        self.assertEqual(caps.target_date(date(2024, 2, 29), '60m'), date(2019, 2, 28))
        self.assertEqual(caps.target_date(date(2025, 1, 3), '1w'), date(2024, 12, 27))

    @patch.object(caps, 'market_caps', return_value={
        'asOf': '2026-12-29', 'values': {'A|EQ': 120, 'B|BE': 40, 'C|EQ': 75}})
    @patch.object(caps, 'fetch_market_caps')
    def test_missing_archive_and_series_change(self, fetch, latest):
        fetch.side_effect = [HTTPError('', 404, '', {}, None),
                             {'A|EQ': 100, 'B|EQ': 40, 'C|EQ': 100}]
        data = caps.compare('1w')
        self.assertEqual(data['fromDate'], '2026-12-21')
        self.assertEqual([row['change'] for row in data['rows']], [20, None, -25])
        caps.compare('1w')
        self.assertEqual(fetch.call_count, 2)

    @patch.object(caps, 'market_caps', return_value={'asOf': '2026-12-29', 'values': {'A|EQ': 20}})
    @patch.object(caps, 'fetch_market_caps', side_effect=TimeoutError())
    def test_network_error_never_shifts_dates(self, fetch, latest):
        data = caps.compare('1m')
        fetch.assert_called_once_with('2026-11-29', all_series=True, prices={})
        self.assertIsNone(data['fromDate'])
        self.assertIsNone(data['rows'][0]['change'])
        self.assertEqual(data['rows'][0]['current'], 20)

    @patch.object(caps, 'market_caps', return_value={
        'asOf': '2026-12-29', 'values': {'A|EQ': 120, 'B|BE': 40, 'C|EQ': 75},
        'prices': {'A|EQ': 90, 'B|BE': 30}})
    @patch.object(caps, 'fetch_market_caps')
    def test_price_change_independent_of_cap_and_missing_closes(self, fetch, latest):
        def report(day, *, all_series, prices):
            prices.update({'A|EQ': 100, 'B|EQ': 20, 'C|EQ': 12})
            return {'A|EQ': 100, 'B|BE': 40, 'C|EQ': 75}
        fetch.side_effect = report
        rows = caps.compare('1w')['rows']
        self.assertEqual([r['change'] for r in rows], [20, 0, 0])
        self.assertEqual([r['price'] for r in rows], [90, 30, None])
        self.assertEqual([r['priceChange'] for r in rows], [-10, None, None])

    @patch.object(caps, 'market_caps', return_value={
        'asOf': '2026-12-30', 'values': {'A|EQ': 120}, 'prices': {'A|EQ': 150}})
    @patch.object(caps, 'fetch_market_caps')
    def test_older_price_report_without_market_cap(self, fetch, latest):
        def old_report(day, *, all_series, prices):
            prices['A|EQ'] = 100
            return {}
        fetch.side_effect = old_report
        data = caps.compare('60m')
        self.assertIsNone(data['fromDate'])
        self.assertEqual(data['priceFromDate'], '2021-12-30')
        self.assertIsNone(data['rows'][0]['change'])
        self.assertEqual(data['rows'][0]['priceChange'], 50)

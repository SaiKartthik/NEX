import unittest

from tabs.deep_research.valuation import peer_valuation, parse_history, chart_history
from unittest.mock import patch


class PeerValuationTests(unittest.TestCase):
    def test_date_alignment_and_invalid_multiples(self):
        rows = parse_history({'datasets': [
            {'metric': 'Price', 'values': [['2026-05-05', '101'], ['2026-05-04', '100'], ['2026-05-06', 99]]},
            {'metric': 'Price to Earning', 'values': [['2026-05-03', 12], ['2026-05-04', 13], ['2026-05-06', -1]]}
        ]})
        self.assertEqual(rows, [['2026-05-04', 100, 13], ['2026-05-05', 101, None], ['2026-05-06', 99, None]])

    @patch('tabs.deep_research.valuation._download', return_value=None)
    def test_download_peers_only_when_requested(self, download):
        data = dict(self.data, financialBasis='Consolidated', companyId='100')
        for i, row in enumerate(data['peers']):
            row['companyId'] = str(i)
        self.assertEqual(list(chart_history(data, False)['series']), ['ABC'])
        download.assert_called_once_with('100', True)
        self.assertEqual(len(chart_history(data, True)['series']), 5)

    def setUp(self):
        self.data = dict(symbol='ABC', metrics={'Stock P/E': {'value': 25}},
                         peers=[dict(url=f'https://www.screener.in/company/P{i}/', pe=pe)
                                for i, pe in enumerate([10, 20, 30, 40, 0, -1, None])])

    def test_range_and_positions(self):
        for pe, expected in [(10, 'below'), (17.5, 'within'), (32.5, 'within'), (40, 'above')]:
            self.data['metrics']['Stock P/E']['value'] = pe
            value = peer_valuation(self.data)
            self.assertEqual(value['position'], expected)
            self.assertEqual(value['median'], 25)
            self.assertAlmostEqual(value['difference'], (pe - 25) * 4)

    def test_exclude_self_duplicates_and_unidentified_rows(self):
        self.data['peers'].extend([self.data['peers'][0], dict(url='https://www.screener.in/company/ABC/', pe=1),
                                   dict(isTarget=True, pe=10), dict(url='https://example.com/', pe=50)])
        self.assertEqual(len(peer_valuation(self.data)['peers']), 4)
        self.data['peers'].pop(1)
        self.assertNotIn('position', peer_valuation(self.data))

    def test_unusable_snapshot(self):
        self.assertNotIn('position', peer_valuation(dict(self.data, warnings=['Screener refresh failed'])))
        for pe in (None, 0, -10):
            self.data['metrics']['Stock P/E']['value'] = pe
            self.assertNotIn('position', peer_valuation(self.data))

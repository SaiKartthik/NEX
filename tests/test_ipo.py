import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tabs.ipo_calendar import ipo


class IpoTests(unittest.TestCase):
    def test_asba_market_lot_and_minimum_bid_are_separate(self):
        fields = [''] * 37
        for index, value in {0:'Issues', 2:'SAMPLE', 7:'3,200', 8:'1600',
                             13:'28-12-2026 10:00:00', 14:'30-12-2026 17:00:00', 36:'IPO'}.items():
            fields[index] = value
        report = '0||1~' + '|'.join(fields) + '~'
        self.assertEqual(ipo.parse_asba_issues(report), {
            ('SAMPLE', '2026-12-28', '2026-12-30'): {'minimumShares':3200, 'marketLot':1600},
        })
        self.assertEqual(ipo.bid_multiple('Total', '1.25'), 1.25)
        self.assertIsNone(ipo.bid_multiple('Retail', '1.25'))

    def test_date_boundaries_deduplication_and_closed_issue_exclusion(self):
        rows = ipo.normalize([
            {'companyName': 'Current', 'issueStartDate': '24-Dec-2026', 'issueEndDate': '26-Dec-2026'},
            {'companyName': 'Upcoming', 'issueStartDate': '28-Dec-2026', 'issueEndDate': '30-Dec-2026'},
            {'companyName': 'Closed', 'issueStartDate': '21-Dec-2026', 'issueEndDate': '23-Dec-2026'},
            {'companyName': 'Pending'},
            {'companyName': 'Current', 'issueStartDate': '24-Dec-2026', 'issueEndDate': '26-Dec-2026'}])
        result = ipo.classify(rows, '2026-12-26')
        self.assertEqual([r['name'] for r in result['current']], ['Current'])
        self.assertEqual([r['name'] for r in result['upcoming']], ['Upcoming'])
        self.assertEqual([r['name'] for r in result['pending']], ['Pending'])
        self.assertIsNone(result['current'][0]['priceBand'])

    def test_nse_csv_column_names(self):
        result = ipo.import_csv('Company Name,ISSUE DESCRIPTION,Security type,Issue Start Date,Issue End Date,Price Band,Lot Size\nSample,IPO,Equity,28-Dec-2099,30-Dec-2099,"100 - 110",125')
        row = result['upcoming'][0]
        self.assertEqual(row['priceBand'], '100 - 110')
        self.assertEqual(row['lotSize'], '125')
        self.assertTrue(result['imported'])

    def test_bad_csv_and_reversed_dates_rejected(self):
        with self.assertRaises(ValueError):
            ipo.import_csv('Wrong,Columns\na,b')
        with self.assertRaises(ValueError):
            ipo.normalize([{'companyName': 'Bad', 'startDate': '30-Dec-2026', 'endDate': '28-Dec-2026'}])

    def test_issue_size_and_security_type_from_nse_and_csv(self):
        rows = ipo.normalize([{'companyName':'Example','issueSize':'29685953','series':'SME','issueType':'Fresh Issue'}, {'companyName':'Missing'}])
        self.assertEqual(rows[0]['issueSize'], '29685953')
        self.assertEqual(rows[0]['securityType'], 'SME')
        self.assertEqual(rows[0]['description'], 'Fresh Issue')
        self.assertIsNone(rows[1]['issueSize'])
        self.assertIsNone(rows[1]['securityType'])
        result = ipo.import_csv('Company Name,Issue Size (Shares),Security Type,Issue Start Date,Issue End Date\nExample,"29,685,953",Equity,28-Dec-2099,30-Dec-2099')
        self.assertEqual(result['upcoming'][0]['issueSize'], '29,685,953')
        self.assertEqual(result['upcoming'][0]['securityType'], 'Equity')

    def test_feed_denial_is_not_reported_as_no_ipos(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(ipo, 'DATA', Path(folder)), patch.object(ipo, 'LAST_RESULT', None), patch.object(ipo, 'LAST_ATTEMPT', 0), patch.object(ipo, 'urlopen', side_effect=HTTPError('url',403,'Denied',{},None)):
            result = ipo.get_ipos()
            self.assertFalse(result['available'])
            self.assertEqual(len(result['warnings']), 2)
            self.assertIsNone(result['fetchedAt'])
            self.assertTrue(ipo.get_ipos()['cached'])

    def test_saved_feed_retains_timestamp_on_failure(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(ipo, 'DATA', Path(folder)), patch.object(ipo, 'LAST_RESULT', None), patch.object(ipo, 'LAST_ATTEMPT', 0), patch.object(ipo, 'urlopen', side_effect=OSError('offline')):
            saved = {'rows': ipo.normalize([{'companyName':'Future','startDate':'2099-12-28','endDate':'2099-12-30'}]), 'fetchedAt':'2026-12-24T12:00:00+05:30'}
            (Path(folder)/'ipo-upcoming.json').write_text(json.dumps(saved), encoding='utf-8')
            result=ipo.get_ipos()
            self.assertTrue(result['available'])
            self.assertEqual(result['upcoming'][0]['name'], 'Future')
            self.assertEqual(result['fetchedAt'], saved['fetchedAt'])


if __name__ == '__main__':
    unittest.main()

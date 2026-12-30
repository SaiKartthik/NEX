import tempfile
import unittest
import sqlite3
import os
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tabs.opportunities import opportunities


class OpportunityTests(unittest.TestCase):
    def test_market_cap_filter_and_missing_sector(self):
        symbols = ['OVER', 'AT', 'UNDER', 'UNKNOWN', 'UNCLASSIFIED']
        caps = {'OVER': 10001, 'AT': 10000, 'UNDER': 9999, 'UNCLASSIFIED': 20000}
        with patch('tabs.opportunities.reference_data.cached_reference',
                   side_effect=[(caps, None), ({'OVER': 'Power'}, None)]):
            eligible, warning = opportunities.enrich_gainers(
                [{'symbol': symbol} for symbol in symbols], '2020-01-03', 10000)
        self.assertEqual([(row['symbol'], row['sector']) for row in eligible],
                         [('OVER', 'Power'), ('UNCLASSIFIED', 'Unclassified')])
        self.assertIn('1 gainer(s) were excluded', warning)

    def test_import_and_screen_full_history(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(opportunities, 'DB', Path(directory) / 'history.sqlite3'):
            first = date.today() - timedelta(days=30)
            for i in range(21):
                day = (first + timedelta(days=i)).isoformat()
                csv_text = 'TradDt,TckrSymb,SctySrs,ClsPric,TtlTrfVal\n'
                csv_text += f'{day},UP,EQ,{100+i},20000000\n'
                csv_text += f'{day},DOWN,EQ,{120-i},20000000\n'
                csv_text += f'{day},SMALL,EQ,{100+i},1000\n'
                opportunities.import_csv(csv_text, day)
            result = opportunities.screen(sessions=21)
            self.assertEqual(result['sessions'], 21)
            self.assertEqual([row['symbol'] for row in result['rows']], ['UP'])
            self.assertAlmostEqual(result['rows'][0]['change20'], 20)
            with self.assertRaisesRegex(ValueError, 'does not match'):
                opportunities.import_csv(f'TradDt,TckrSymb,SctySrs,ClsPric\n{day},UP,EQ,120\n', first.isoformat())
            opportunities.import_csv(f'TradDt,TckrSymb,SctySrs,ClsPric,TtlTrfVal\n{day},UP,EQ,120,20000000\n', day)
            with closing(sqlite3.connect(opportunities.DB)) as connection:
                self.assertEqual(connection.execute('SELECT COUNT(*) FROM prices WHERE date = ?', (day,)).fetchone()[0], 1)

    def test_missing_history_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(opportunities, 'DB', Path(directory) / 'missing.sqlite3'):
            result = opportunities.screen()
            self.assertEqual(result['rows'], [])
            self.assertIn('No NSE history', result['warning'])

    def test_selected_day_count_and_date(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(opportunities, 'DB', Path(directory)/'history.sqlite3'):
            for day, price in [('2020-01-02',100),('2020-01-03',110),('2020-01-06',121)]:
                opportunities.import_csv(f'SYMBOL,SERIES,CLOSE,TOTTRDVAL\nUP,EQ,{price},20000000',day)
            result=opportunities.screen(cutoff=date(2020,1,3),sessions=2)
            self.assertEqual(result['asOf'],'2020-01-03')
            self.assertEqual(result['requiredSessions'],2)
            self.assertAlmostEqual(result['rows'][0]['change'],10)
            self.assertFalse(opportunities.screen(cutoff=date(2020,1,3),sessions=3)['rows'])
            self.assertEqual(opportunities.session_count('365'), 365)
            for count in ('', '1', '366', '2.5'):
                with self.assertRaises(ValueError):
                    opportunities.session_count(count)

    def test_csv_retention_only_removes_managed_files(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(opportunities, 'CSV_DIR', Path(directory)):
            root = Path(directory)
            now = 2_000_000_000
            for index in range(402):
                day = date(2020, 1, 1) + timedelta(days=index)
                path = root / f'BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv'
                path.write_text('test')
                os.utime(path, (now-index, now-index))
            expired = root / 'BhavCopy_NSE_CM_0_0_0_20190101_F_0000.csv'
            expired.write_text('test')
            os.utime(expired, (now-60*86400, now-60*86400))
            within_retention = root / 'BhavCopy_NSE_CM_0_0_0_20190102_F_0000.csv'
            within_retention.write_text('keep')
            os.utime(within_retention, (now-31*86400, now-31*86400))
            unrelated = root / 'my-notes.csv'
            unrelated.write_text('keep')
            with patch.object(opportunities, 'MAX_CSV_FILES', 500):
                opportunities.prune_csv_cache(now)
            self.assertTrue(within_retention.exists())
            opportunities.prune_csv_cache(now)
            self.assertFalse(expired.exists())
            self.assertEqual(len(list(root.glob('BhavCopy*.csv'))), 400)
            self.assertTrue(unrelated.exists())

    def test_sqlite_retention_expires_and_limits_sessions(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(opportunities, 'DB', Path(directory)/'history.sqlite3'):
            now = datetime(2025, 1, 31, tzinfo=timezone.utc)
            first_session = date(2020, 1, 1)
            session_limit = opportunities.MAX_SQLITE_SESSIONS
            least_recent_import = (first_session + timedelta(days=session_limit)).isoformat()
            with closing(sqlite3.connect(opportunities.DB)) as connection:
                connection.execute(opportunities.SCHEMA)
                rows = []
                for index in range(session_limit + 1):
                    trading_day = (first_session + timedelta(days=index)).isoformat()
                    imported = (now - timedelta(minutes=index)).isoformat()
                    rows.append((trading_day, 'A', 'EQ', 100, 1, 2, imported))
                # Retention is measured from import time, even for old trading dates.
                age_limit = timedelta(days=opportunities.RETENTION['sqlite_days'])
                rows.append(('2019-01-01', 'OLD', 'EQ', 100, 1, 2,
                             (now - age_limit).isoformat()))
                connection.executemany('INSERT INTO prices VALUES (?,?,?,?,?,?,?)', rows)
                connection.commit()
            self.assertEqual(opportunities.prune_sqlite_history(now), 2)
            with closing(sqlite3.connect(opportunities.DB)) as connection:
                remaining = {row[0] for row in connection.execute('SELECT DISTINCT date FROM prices')}
                self.assertEqual(len(remaining), session_limit)
                self.assertNotIn('2019-01-01', remaining)
                self.assertNotIn(least_recent_import, remaining)
                self.assertIn(first_session.isoformat(), remaining)
            self.assertEqual(opportunities.prune_sqlite_history(now), 0)
